"""The policy verifier: which files it takes, what only the submission file may be, and how the intake's three outcomes become the result `./forshor check` reads.
The intake itself (Lean, the mirror, ForShor) is stubbed: it is tested in evaluation/export_v2/pytests/test_intake_v2.py and was run for real on both boards."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import redirect_stderr
from io import StringIO
import json
from pathlib import Path
import sys
import tempfile
from threading import Event
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).parent))
import policy_verifier as pv  # noqa: E402

PP = "import ForShor.X\nnamespace PolicySubmission\ndef policy := 1\nend PolicySubmission\n"
PTP = "import ForShor.X\nnamespace PTPPolicySubmission\ndef policy := 1\nend PTPPolicySubmission\n"
OLD = "import TableGeneration.Policy\nnamespace TableGeneration.Submission.Policy\ndef implementation := 1\nend TableGeneration.Submission.Policy\n"


def stub(tmp: Path, outcome: dict) -> list:
    """A command that stands in for evaluation/intake_v2.py: writes `outcome` where --out says and a verification where --verification-out says."""
    script = tmp / "stub_intake.py"
    script.write_text("import json, sys\n"
                      "a = sys.argv\n"
                      f"o = {outcome!r}\n"
                      "open(a[a.index('--out') + 1], 'w').write(json.dumps(o))\n"
                      "if o.get('verified'):\n"
                      "    open(a[a.index('--verification-out') + 1], 'w').write('{}')\n"
                      "open('args.json', 'w').write(json.dumps(a))\n"
                      "sys.exit(0 if o.get('verified') else 1)\n")
    return [sys.executable, str(script)]


class PolicyVerifier(unittest.TestCase):
    def setUp(self):
        self.t = tempfile.TemporaryDirectory()
        self.tmp = Path(self.t.name)
        self.repo = self.tmp / "repo"
        (self.repo / "TableGeneration/Submission").mkdir(parents=True)
        self.out = self.tmp / "out"
        (self.tmp / "forshor").mkdir()

    def tearDown(self):
        self.t.cleanup()

    def write(self, text):
        (self.repo / pv.SUBMISSION).write_text(text)

    def run_pv(self, outcome=None, files=None, ok=True, env=None, preflight=False):
        changed = lambda repo: (ok, [pv.SUBMISSION] if files is None else files, "Compared base...head.")
        env = {"FORSHOR_TREE": str(self.tmp / "forshor")} if env is None else env
        code = pv.run(self.repo, self.out, get_changed_files=changed, env=env, intake=stub(self.tmp, outcome or {"verified": True, "policy": {"digest": "a" * 64, "mode": "PhaseProduct", "bands": 1, "forshorPolicy": True}}), preflight=preflight)
        return code, json.loads((self.out / "table-generation-submission-result.json").read_text())

    def test_the_two_policy_namespaces_are_this_verifiers_and_a_table_generator_file_is_not(self):
        for text, expected in ((PP, True), (PTP, True), (OLD, False), ("def x := 1\n", False)):
            self.write(text)
            self.assertEqual(pv.applies(self.repo), expected, text[:40])
        self.assertFalse(pv.applies(self.tmp / "nowhere"))

    def test_a_verified_policy_is_a_successful_full_result_with_its_verification(self):
        self.write(PP)
        code, result = self.run_pv()
        self.assertEqual((code, result["status"], result["phase"], result["kind"]), (0, "success", "full", "policy"))
        self.assertEqual(result["verification"], "verification.json")
        self.assertTrue((self.out / "verification.json").exists() and (self.out / "table-generation-summary.md").exists())
        args = json.loads((self.tmp / "repo" / "args.json").read_text())
        self.assertIn("--no-publish", args)
        self.assertEqual(args[args.index("--lean-policy") + 1], str(self.repo.resolve() / pv.SUBMISSION))
        self.assertEqual(args[args.index("--tree") + 1], str(self.repo.resolve()), "the STO tree defaults to the repository")
        self.assertNotIn("--publisher-url", args, "the verifier never publishes and needs no publisher")

    def test_a_refusal_names_its_stage_and_a_failed_run_is_not_called_a_verdict(self):
        self.write(PP)
        code, result = self.run_pv({"refused": True, "stage": "lexical", "reason": "ForShor's lexical gate refused the file"})
        self.assertEqual((code, result["status"]), (1, "failure"))
        self.assertEqual(result["checks"][-1]["name"], "lexical")
        self.assertIsNone(result["verification"])
        code, result = self.run_pv({"failed": True, "error": "OSError: no space left"})
        self.assertEqual(code, 1)
        self.assertIn("not a verdict", result["checks"][-1]["details"])

    def test_a_crashed_intake_cannot_reuse_the_previous_success(self):
        self.write(PP)
        self.assertEqual(self.run_pv()[0], 0)
        code = pv.run(self.repo, self.out, get_changed_files=lambda _: (True, [pv.SUBMISSION], "Compared base...head."),
                      env={"FORSHOR_TREE": str(self.tmp / "forshor")}, intake=[sys.executable, "-c", "raise SystemExit(2)"])
        result = json.loads((self.out / "table-generation-submission-result.json").read_text())
        self.assertEqual((code, result["status"], result["verification"]), (1, "failure", None))
        self.assertIn("no usable result (exit 2)", result["checks"][-1]["details"])
        self.assertFalse((self.out / "verification.json").exists())

    def test_overlapping_wrappers_do_not_touch_the_active_owners_outputs(self):
        import verifier

        self.write(PP)
        changed = lambda _: (True, [pv.SUBMISSION], "Compared base...head.")
        command = stub(self.tmp, {"verified": True, "policy": {"digest": "a" * 64, "mode": "PhaseProduct", "bands": 1}})
        ready, release = Event(), Event()
        real_run = pv.subprocess.run

        def pause_before_read(*args, **kwargs):
            proc = real_run(*args, **kwargs)
            ready.set()  # The child wrote the receipt and result, but the owner has not read them yet.
            self.assertTrue(release.wait(5))
            return proc

        read_text, read_bytes = Path.read_text, Path.read_bytes

        def no_read(read):
            def checked(path, *args, **kwargs):
                self.assertFalse(path.resolve().is_relative_to(self.out.resolve()), f"contender read {path}")
                return read(path, *args, **kwargs)
            return checked

        with patch.object(pv.subprocess, "run", pause_before_read), ThreadPoolExecutor(max_workers=1) as pool:
            owner = pool.submit(pv.run, self.repo, self.out, get_changed_files=changed,
                                env={"FORSHOR_TREE": str(self.tmp / "forshor")}, intake=command)
            try:
                self.assertTrue(ready.wait(5))
                before = {p.name: p.read_bytes() for p in self.out.iterdir()}
                self.assertIn("verification.json", before)
                self.assertIn("intake-result.json", before)
                stderr = StringIO()
                argv = ["verifier.py", "--repo", str(self.repo), "--out-dir", str(self.out)]
                with (redirect_stderr(stderr), patch.object(Path, "read_text", no_read(read_text)),
                      patch.object(Path, "read_bytes", no_read(read_bytes)), patch.object(sys, "argv", argv)):
                    self.assertEqual(pv.run(self.repo, self.out, get_changed_files=changed, preflight=True), 2)
                    self.assertEqual(verifier.main(), 2)
                self.assertEqual(stderr.getvalue().count("another verification attempt owns"), 2)
                self.assertEqual({p.name: p.read_bytes() for p in self.out.iterdir()}, before)
            finally:
                release.set()
            self.assertEqual(owner.result(timeout=5), 0)
        self.assertEqual(json.loads((self.out / "table-generation-submission-result.json").read_text())["status"], "success")
        self.assertEqual(pv.run(self.repo, self.out, get_changed_files=changed, preflight=True), 0)

    def test_success_receipt_from_a_failed_process_is_not_accepted(self):
        self.write(PP)
        command = stub(self.tmp, {"verified": True, "policy": {"digest": "a" * 64, "mode": "PhaseProduct", "bands": 1}})
        script = Path(command[1])
        script.write_text(script.read_text().replace("sys.exit(0 if o.get('verified') else 1)", "sys.exit(2)"))
        code = pv.run(self.repo, self.out, get_changed_files=lambda _: (True, [pv.SUBMISSION], "Compared base...head."),
                      env={"FORSHOR_TREE": str(self.tmp / "forshor")}, intake=command)
        self.assertEqual(code, 1)
        self.assertFalse((self.out / "verification.json").exists())

    def test_only_the_submission_file_may_change(self):
        self.write(PP)
        for extra in ("TableGeneration/Submission/Policy/Helper.lean", "lakefile.lean", "README.md"):
            code, result = self.run_pv(files=[pv.SUBMISSION, extra])
            self.assertEqual(code, 1, extra)
            self.assertIn(extra, result["checks"][0]["details"])
        code, _ = self.run_pv(files=[])
        self.assertEqual(code, 0, "no file list (a local run with no base) is the comparison skipped, said so, not a failure here")
        code, result = self.run_pv(ok=False)
        self.assertEqual(code, 1)
        self.assertEqual(result["checks"][0]["status"], "failure")

    def test_memory_stop_is_visible_in_the_result_and_run_summary(self):
        self.write(PTP)
        code, result = self.run_pv({"refused": True, "stage": "memory", "reason": "killed: memory 12.04 GB > cap 12.0 GB"})
        self.assertEqual(code, 1)
        self.assertEqual(result["checks"][-1]["name"], "memory")
        summary = (self.out / "table-generation-summary.md").read_text()
        self.assertIn("Stopped: memory limit reached", summary)
        self.assertIn("This is not a verdict on your policy", summary)
        self.assertIn("We're working towards supporting submissions that need more memory", summary)

    def test_timeout_is_not_a_verdict_in_the_shared_summary(self):
        self.write(PP)
        for outcome in ({"refused": True, "reason": "circuit extraction reached its time limit"},
                        {"failed": True, "error": "circuit extraction reached its time limit"}):
            with self.subTest(outcome=outcome):
                code, result = self.run_pv({**outcome, "stage": "timeout"})
                self.assertEqual((code, result["checks"][-1]["name"], result["verification"]), (1, "timeout", None))
                self.assertIn("Stopped: time limit reached.** This is not a verdict", (self.out / "table-generation-summary.md").read_text())

    def test_the_trusted_environment_must_be_prepared(self):
        self.write(PP)
        code, result = self.run_pv(env={})
        self.assertEqual(code, 1)
        self.assertEqual(result["checks"][-1]["name"], "trees")

    def test_result_is_bound_to_the_pr_head_and_exact_hosted_attempt(self):
        self.write(PP)
        env = {"FORSHOR_TREE": str(self.tmp / "forshor"), "GITHUB_REPOSITORY": "zapatacomputing/forshor-submissions",
               "GITHUB_RUN_ID": "123", "GITHUB_RUN_ATTEMPT": "2", "TABLE_GEN_PR_NUMBER": "12", "TABLE_GEN_HEAD_SHA": "a" * 40}
        code, result = self.run_pv(env=env)
        self.assertEqual(code, 0)
        self.assertEqual(result["metadata"]["head_sha"], "a" * 40)
        self.assertEqual(result["metadata"]["run_id"], "123")
        self.assertEqual(result["metadata"]["run_attempt"], "2")
        self.assertEqual(result["metadata"]["pr_number"], "12")

    def test_the_syntax_gate_for_table_generators_steps_aside_for_a_policy_file_and_only_for_that(self):
        """CI runs the table-generator syntax-gate script before the verifier, in the submission's directory; it must not fail a policy submission."""
        import subprocess
        script = Path(__file__).parent / "test_submission_syntax_gate.py"
        self.write(PP)
        done = subprocess.run([sys.executable, str(script)], cwd=self.repo, capture_output=True, text=True, timeout=120)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertIn("not applicable to a policy submission", done.stdout)

    def test_the_preflight_checks_the_files_and_runs_no_lean(self):
        self.write(PP)
        code, result = self.run_pv(env={}, preflight=True)
        self.assertEqual((code, result["phase"]), (0, "preflight"))
        self.assertFalse((self.tmp / "repo" / "args.json").exists(), "nothing was run")
        code, _ = self.run_pv(files=[pv.SUBMISSION, "x"], env={}, preflight=True)
        self.assertEqual(code, 1)


HOSTILE = ("\\documentclass{article}\n\\immediate\\write18{touch CANARY}\n\\input{/etc/passwd}\n@everyone <script>alert(1)</script> ```\n" + "x" * 60000 + "\r\n\tend\n")


def carrying_stub(tmp: Path, wrong: bool = False) -> list:
    """An intake stand-in that behaves like the real one with --summary: the verification carries the hash of the file it was given (`wrong`: of another file)."""
    script = tmp / "stub_intake2.py"
    script.write_text("import hashlib, json, sys\n"
                      "a = sys.argv\n"
                      "digest = hashlib.sha256(open(a[a.index('--summary') + 1], 'rb').read() + (b'x' if " + repr(wrong) + " else b'')).hexdigest() if '--summary' in a else None\n"
                      "o = {'verified': True, 'policy': {'digest': 'a' * 64, 'mode': 'PhaseProduct', 'bands': 1, 'forshorPolicy': True}}\n"
                      "open(a[a.index('--out') + 1], 'w').write(json.dumps(o))\n"
                      "open(a[a.index('--verification-out') + 1], 'w').write(json.dumps({'summarySha256': digest}))\n"
                      "open('args.json', 'w').write(json.dumps(a))\n")
    return [sys.executable, str(script)]


class OptionalSummary(unittest.TestCase):
    """The optional TableGeneration/Submission/summary.tex: the rules are enforced here (never by compiling), it rides along to the intake as a path, it cannot be submitted
    alone, and nothing else may be added beside it."""

    def setUp(self):
        self.t = tempfile.TemporaryDirectory()
        self.tmp = Path(self.t.name)
        self.repo = self.tmp / "repo"
        (self.repo / "TableGeneration/Submission").mkdir(parents=True)
        (self.repo / pv.SUBMISSION).write_text(PP)
        self.out = self.tmp / "out"
        (self.tmp / "forshor").mkdir()
        self.env = {"FORSHOR_TREE": str(self.tmp / "forshor")}

    def tearDown(self):
        self.t.cleanup()

    def summary_path(self):
        return self.repo / pv.SUMMARY

    def run_pv(self, files=None, intake=None, preflight=False, env=None):
        files = [pv.SUBMISSION, pv.SUMMARY] if files is None else files
        code = pv.run(self.repo, self.out, get_changed_files=lambda repo: (True, files, "Compared base...head."), env=self.env if env is None else env,
                      intake=intake or carrying_stub(self.tmp), preflight=preflight)
        return code, json.loads((self.out / "table-generation-submission-result.json").read_text())

    def test_the_summary_path_is_the_agreed_one_and_the_rules_are_the_shared_module(self):
        self.assertEqual(pv.SUMMARY, "TableGeneration/Submission/summary.tex")
        self.assertIs(pv.summary_tex.problem, __import__("summary_tex").problem)

    def test_policy_only_is_unchanged_and_runs_no_summary_option(self):
        code, result = self.run_pv(files=[pv.SUBMISSION], intake=stub(self.tmp, {"verified": True, "policy": {"digest": "a" * 64, "mode": "PhaseProduct", "bands": 1, "forshorPolicy": True}}))
        self.assertEqual((code, result["status"]), (0, "success"))
        self.assertIsNone(result["summary"])
        self.assertNotIn("--summary", json.loads((self.repo / "args.json").read_text()))
        self.assertEqual([c["name"] for c in result["checks"]], ["changed files", "policy"], "no summary check is reported when there is no summary")

    def test_policy_and_summary_pass_the_file_by_path_and_record_its_hash(self):
        self.summary_path().write_bytes(HOSTILE.encode())
        code, result = self.run_pv()
        self.assertEqual((code, result["status"]), (0, "success"), result["checks"])
        args = json.loads((self.repo / "args.json").read_text())
        self.assertEqual(args[args.index("--summary") + 1], str(self.repo.resolve() / pv.SUMMARY))
        import hashlib
        self.assertEqual(result["summary"], {"sha256": hashlib.sha256(HOSTILE.encode()).hexdigest(), "bytes": len(HOSTILE.encode())})
        self.assertEqual([c["name"] for c in result["checks"]], ["changed files", "summary", "policy"])
        self.assertIn("never compiled or run", result["checks"][1]["details"])

    def tree_engine(self, wrong=False):
        """An ENGINE_PYTHON stand-in for `python -m tree_route.verify`: like the real one it takes --summary, and its verification carries the hash of the file it
        was given (`wrong`: of another file). It records its arguments."""
        script = self.tmp / "stub_tree_engine.py"
        script.write_text("import hashlib, json, sys\n"
                          "a = sys.argv\n"
                          "carried = {}\n"
                          "if '--summary' in a:\n"
                          "    data = open(a[a.index('--summary') + 1], 'rb').read() + (b'x' if " + repr(wrong) + " else b'')\n"
                          "    carried = {'summarySource': data.decode(), 'summarySha256': hashlib.sha256(data).hexdigest(), 'summaryBytes': len(data)}\n"
                          "open(a[a.index('--out') + 1], 'w').write(json.dumps({'status': 'success', 'stage': 'full', 'verified': True, 'refused': False, 'claim': {'qubits': 4213}}))\n"
                          "open(a[a.index('--verification-out') + 1], 'w').write(json.dumps({**carried, 'digest': 'a' * 64, 'publishable': True, 'printed': {'raw': {'bands': [{}]}}}))\n"
                          "import os\n"
                          "open(os.environ['TREE_ARGS'], 'w').write(json.dumps(a))\n")
        wrapper = self.tmp / "stub_tree_engine.sh"          # ENGINE_PYTHON is run as `$ENGINE_PYTHON -m tree_route.verify ...`: drop the `-m module`
        wrapper.write_text(f"#!/bin/sh\nshift 2\nexec {sys.executable} {script} \"$@\"\n")
        wrapper.chmod(0o755)
        return wrapper

    def run_tree(self, wrong=False):
        (self.repo / pv.SUBMISSION).write_text("namespace TreePolicySubmission\nend TreePolicySubmission\n")
        return self.run_pv(env={**self.env, "ENGINE_PYTHON": str(self.tree_engine(wrong)), "TREE_ARGS": str(self.tmp / "tree-args.json")})

    def stopped_tree_engine(self, out):
        """An ENGINE_PYTHON stand-in whose tree route stops: it writes `out` as its --out file and no verification."""
        script = self.tmp / "stub_tree_stop.py"
        script.write_text("import json, sys\n"
                          "a = sys.argv\n"
                          f"open(a[a.index('--out') + 1], 'w').write(json.dumps({out!r}))\n")
        wrapper = self.tmp / "stub_tree_stop.sh"
        wrapper.write_text(f"#!/bin/sh\nshift 2\nexec {sys.executable} {script} \"$@\"\n")
        wrapper.chmod(0o755)
        return wrapper

    def test_a_tree_stop_names_the_check_it_carries_and_old_results_still_name_the_stage(self):
        """A stop that the tree route tags with its fault is reported as that fault (the notifier and the CLI treat it as "could not complete", not as a
        rejection), under the check the fault names, not under the stage it stopped at; a result without the tag keeps naming the stage."""
        (self.repo / pv.SUBMISSION).write_text("namespace TreePolicySubmission\nend TreePolicySubmission\n")
        base = {"stage": "mirror", "detail": "the Python mirror disagrees", "verified": False, "refused": False, "claim": None}
        for out, name, start in (({**base, "status": "tool-failure", "check": "verification", "fault": "deterministic", "deterministic": True}, "verification",
                                  pv.NOT_A_VERDICT + pv.DETERMINISTIC_NOTE),
                                 ({**base, "status": "tool-failure", "check": "verification", "fault": "tool"}, "verification", pv.TOOL_FAILED),
                                 ({**base, "status": "unverified", "detail": "no fault key"}, "mirror", pv.TOOL_FAILED)):
            env = {**self.env, "ENGINE_PYTHON": str(self.stopped_tree_engine(out))}
            code, result = self.run_pv(files=[pv.SUBMISSION], env=env)
            self.assertEqual(code, 1)
            last = result["checks"][-1]
            self.assertEqual((last["name"], last["status"]), (name, "failure"), result["checks"])
            self.assertTrue(last["details"].startswith(start), last["details"])

    def test_a_tree_with_a_summary_passes_the_file_to_the_tree_route_and_its_record_carries_it(self):
        """Regression: the tree route never received the summary, so the record carried none, and the publisher refused every tree that had a summary.tex
        ("Summary evidence does not match") after the whole verification had run."""
        self.summary_path().write_bytes(HOSTILE.encode())
        code, result = self.run_tree()
        self.assertEqual((code, result["status"]), (0, "success"), result["checks"])
        args = json.loads((self.tmp / "tree-args.json").read_text())
        self.assertEqual(args[args.index("--summary") + 1], str(self.repo.resolve() / pv.SUMMARY))
        import hashlib
        self.assertEqual(result["summary"], {"sha256": hashlib.sha256(HOSTILE.encode()).hexdigest(), "bytes": len(HOSTILE.encode())})
        self.assertEqual(json.loads((self.out / "verification.json").read_text())["summarySha256"], hashlib.sha256(HOSTILE.encode()).hexdigest())
        self.assertEqual([c["name"] for c in result["checks"]], ["changed files", "summary", "tree"])

    def test_a_tree_without_a_summary_runs_no_summary_option(self):
        (self.repo / pv.SUBMISSION).write_text("namespace TreePolicySubmission\nend TreePolicySubmission\n")
        code, result = self.run_pv(files=[pv.SUBMISSION], env={**self.env, "ENGINE_PYTHON": str(self.tree_engine()), "TREE_ARGS": str(self.tmp / "tree-args.json")})
        self.assertEqual((code, result["status"]), (0, "success"), result["checks"])
        self.assertNotIn("--summary", json.loads((self.tmp / "tree-args.json").read_text()))
        self.assertIsNone(result["summary"])

    def test_a_tree_verification_that_does_not_carry_the_checked_file_is_not_a_success(self):
        self.summary_path().write_text("hello\n")
        code, result = self.run_tree(wrong=True)
        self.assertEqual(code, 1)
        self.assertIn("does not carry the summary", result["checks"][-1]["details"])
        self.assertIsNone(result["verification"])

    def test_a_tree_stopped_on_a_limit_names_the_memory_or_timeout_check_and_gets_the_banner(self):
        """The tree route says `check` for a resource stop (its stage stays in `stage`): the check is then `memory` or `timeout`, which `summary()` and the notifier
        already read as not-a-verdict. A result without `check` still names the stage."""
        for check in ("memory", "timeout"):
            self.tree_stop = {"status": "unverified", "stage": "full-qubits", "check": check, "detail": "x reached while proving", "verified": False, "refused": False}
            code, result = self.run_tree_stop()
            self.assertEqual((code, result["checks"][-1]["name"], result["checks"][-1]["status"] == "success"), (1, check, False))
            text = (self.out / "table-generation-summary.md").read_text()
            self.assertIn("Stopped: memory limit reached" if check == "memory" else "Stopped: time limit reached", text)
        self.tree_stop = {"status": "unverified", "stage": "widths", "detail": "d", "verified": False, "refused": False}
        self.assertEqual(self.run_tree_stop()[1]["checks"][-1]["name"], "widths")

    def run_tree_stop(self):
        script = self.tmp / "stub_stop.py"
        script.write_text("import json, sys\n"
                          f"o = {self.tree_stop!r}\n"
                          "open(sys.argv[sys.argv.index('--out') + 1], 'w').write(json.dumps(o))\n")
        wrapper = self.tmp / "stub_stop.sh"
        wrapper.write_text(f"#!/bin/sh\nshift 2\nexec {sys.executable} {script} \"$@\"\n")
        wrapper.chmod(0o755)
        (self.repo / pv.SUBMISSION).write_text("namespace TreePolicySubmission\nend TreePolicySubmission\n")
        return self.run_pv(files=[pv.SUBMISSION], env={**self.env, "ENGINE_PYTHON": str(wrapper)})

    def test_a_summary_alone_is_not_a_submission(self):
        self.summary_path().write_text("hello\n")
        code, result = self.run_pv(files=[pv.SUMMARY])
        self.assertEqual(code, 1)
        self.assertEqual(result["checks"][0]["name"], "changed files")
        self.assertTrue(result["checks"][0]["details"].startswith("a submission needs a policy"), result["checks"][0]["details"])
        self.assertFalse((self.repo / "args.json").exists(), "nothing ran")

    def test_nothing_else_may_be_added_beside_the_pair(self):
        self.summary_path().write_text("hello\n")
        for extra in ("TableGeneration/Submission/notes.tex", "TableGeneration/Submission/Policy/summary.tex", "TableGeneration/Submission/Policy/Helper.lean", "README.md",
                      ".github/workflows/x.yml", "TableGeneration/Submission/Summary.tex"):
            code, result = self.run_pv(files=[pv.SUBMISSION, pv.SUMMARY, extra])
            self.assertEqual(code, 1, extra)
            self.assertTrue(result["checks"][0]["details"].startswith("only TableGeneration/Submission/Policy.lean"), result["checks"][0]["details"])
            self.assertIn(extra, result["checks"][0]["details"])
            self.assertEqual(len(result["checks"]), 1, "the summary is not even looked at when the file list is wrong")

    def test_each_rule_names_itself_and_stops_before_any_lean(self):
        cases = {"symlink": "symbolic link", "directory": "not a directory", "oversize": "limit is 102,400", "latin1": "must be UTF-8", "nul": "U+0000", "escape": "U+001B", "empty": "is empty"}
        for name, expected in cases.items():
            path = self.summary_path()
            if path.is_symlink() or path.is_file():
                path.unlink()
            elif path.is_dir():
                path.rmdir()
            if name == "symlink":
                (self.tmp / "real.tex").write_text("fine\n")
                path.symlink_to(self.tmp / "real.tex")
            elif name == "directory":
                path.mkdir()
            else:
                path.write_bytes({"oversize": b"a" * 102401, "latin1": b"caf\xe9\n", "nul": b"a\x00b\n", "escape": b"a\x1b[31mb\n", "empty": b""}[name])
            (self.repo / "args.json").unlink(missing_ok=True)
            code, result = self.run_pv()
            self.assertEqual(code, 1, name)
            failing = [c for c in result["checks"] if c["status"] == "failure"]
            self.assertEqual([c["name"] for c in failing], ["summary"], name)
            self.assertIn(expected, failing[0]["details"], name)
            self.assertIn("summary.tex", failing[0]["details"])
            self.assertFalse((self.repo / "args.json").exists(), f"{name}: the intake did not run")
            self.assertIsNone(result["verification"])

    def test_a_deleted_summary_in_the_file_list_is_refused(self):
        code, result = self.run_pv()           # listed as changed, absent on disk
        self.assertEqual(code, 1)
        self.assertIn("deleted or renamed", result["checks"][-1]["details"])

    def test_the_preflight_checks_the_summary_too_and_runs_no_lean(self):
        self.summary_path().write_bytes(b"a\x00")
        code, result = self.run_pv(preflight=True, env={})
        self.assertEqual((code, result["phase"]), (1, "preflight"))
        self.assertEqual(result["checks"][-1]["name"], "summary")
        self.summary_path().write_text("fine\n")
        code, result = self.run_pv(preflight=True, env={})
        self.assertEqual((code, result["phase"]), (0, "preflight"))

    def test_a_verification_that_does_not_carry_the_checked_file_is_not_a_success(self):
        self.summary_path().write_text("hello\n")
        code, result = self.run_pv(intake=carrying_stub(self.tmp, wrong=True))
        self.assertEqual(code, 1)
        self.assertIn("does not carry the summary", result["checks"][-1]["details"])
        self.assertIsNone(result["verification"])

    def test_the_summary_is_never_compiled_or_executed(self):
        """The only subprocess the verifier starts is the intake command; the TeX in the file is not run, and the intake is handed a path, never the text."""
        self.summary_path().write_bytes(HOSTILE.encode())
        started = []
        real = pv.subprocess.run

        def recording(cmd, *a, **k):
            started.append(list(cmd))
            return real(cmd, *a, **k)
        pv.subprocess.run = recording
        try:
            code, _ = self.run_pv()
        finally:
            pv.subprocess.run = real
        self.assertEqual(code, 0)
        self.assertEqual(len(started), 1, started)
        self.assertEqual(Path(started[0][1]).name, "stub_intake2.py")
        self.assertFalse(any("tex" in Path(part).name.lower() and Path(part).name != "summary.tex" for part in started[0][:2]), "no TeX engine")
        self.assertFalse(any("write18" in part for part in started[0]), "the text itself is not in the command line")
        self.assertFalse(list(self.tmp.rglob("CANARY")), "nothing ran the \\write18 line")


DESIGN = "def submittedDesign : Shor.SubmissionDesign := { readout := .coherent }\n"
MEASURED = "def submittedDesign : Shor.SubmissionDesign := { readout := .semiclassical }\n"
B2 = "def submittedPrimitive : Shor.PrimitiveSynthesis := .catalyticB2\n"
B3 = "def submittedPrimitive : Shor.PrimitiveSynthesis := .adaptiveB3\n"
#: The PhaseProduct-board entry an order-finding design takes as its input (R:pp-input-missing without it).
ENTRY = 'def phaseProductEntry : String := "' + "ab" * 20 + '"\n'


def with_design(text, declaration):
    """`text` with `declaration` at column 0 inside its board namespace, where Lean reads the selector."""
    return text.replace("def policy := 1\n", declaration + "def policy := 1\n")


class ReadoutQualification(unittest.TestCase):
    """Which build the verifier job asks for. It is the job that PRODUCES the receipt, so a measured receipt exists
    only if this job passed `--qualify-readout` -- and an ordinary submission must take the build it always took."""

    def setUp(self):
        self.t = tempfile.TemporaryDirectory()
        self.tmp = Path(self.t.name)
        self.repo = self.tmp / "repo"
        (self.repo / "TableGeneration/Submission").mkdir(parents=True)
        self.out = self.tmp / "out"
        (self.tmp / "forshor").mkdir()

    def tearDown(self):
        self.t.cleanup()

    def run_pv(self, text):
        (self.repo / pv.SUBMISSION).write_text(text)
        code = pv.run(self.repo, self.out, get_changed_files=lambda repo: (True, [pv.SUBMISSION], "Compared base...head."),
                      env={"FORSHOR_TREE": str(self.tmp / "forshor")},
                      intake=stub(self.tmp, {"verified": True, "policy": {"digest": "a" * 64, "mode": "PhaseProduct", "bands": 1, "forshorPolicy": True}}))
        result = json.loads((self.out / "table-generation-submission-result.json").read_text())
        argv_path = self.repo / "args.json"
        if not argv_path.exists():
            return code, result, None
        # Each case gets its own temporary root, so compare the SHAPE of the command, not where it ran.
        return code, result, [part.replace(str(self.tmp), "$TMP") for part in json.loads(argv_path.read_text())]

    def test_a_declared_semiclassical_readout_asks_for_the_measured_build(self):
        # THE LINK. Production change that would fail this: scripts/policy_verifier.py not passing
        # `--qualify-readout`, which is exactly the state found before this check -- the verifier job then emits a coherent
        # receipt with no `localReadoutQualification` and the publisher has nothing to establish an origin for.
        code, result, argv = self.run_pv(with_design(PP, ENTRY + MEASURED))
        self.assertEqual((code, result["status"]), (0, "success"))
        self.assertIn("--qualify-readout", argv)

    def test_an_ordinary_submission_asks_for_exactly_the_build_it_always_did(self):
        # Production change that would fail this: passing `--qualify-readout` unconditionally, which would change the
        # ForShor build for every submission. Omission and the explicit default must give the SAME command.
        omitted = self.run_pv(PP)[2]
        self.assertNotIn("--qualify-readout", omitted)
        for text in (with_design(PP, DESIGN), PTP, with_design(PTP, DESIGN)):
            self.setUp()
            self.assertEqual(self.run_pv(text)[2], omitted)

    def test_the_explicit_default_readout_is_identical_to_omission(self):
        # an explicit default token is identical to omission. Production
        # change that would fail this: recognising `submittedDesign` by its token rather than through
        # `policy_source.default_selectors`, which would send the default down the measured build.
        for text in (PP, with_design(PP, DESIGN)):
            (self.repo / pv.SUBMISSION).write_text(text)
            self.assertEqual(pv.submitted_readout(self.repo), "coherent")

    def test_an_unrecognised_readout_refuses_before_anything_is_built(self):
        # Production change that would fail this: defaulting an unreadable declaration to the coherent build, which
        # would compile a policy while ignoring the readout its author asked for.
        code, result, argv = self.run_pv(with_design(PP, MEASURED.replace(".semiclassical", ".teleported")))
        self.assertEqual((code, result["status"]), (1, "failure"))
        self.assertEqual(result["checks"][-1]["name"], "policy-source")
        self.assertIn("submittedDesign", result["checks"][-1]["details"])
        self.assertIsNone(argv, "no build was started")
        self.assertIsNone(result["verification"])
        self.assertFalse((self.out / "verification.json").exists(), "and no receipt was left behind")

    def test_the_recogniser_is_the_source_gates_own_and_not_a_second_spelling(self):
        # Production change that would fail this: a private copy of the readout grammar in the verifier. The CI
        # source gate, this job and `evaluation/intake_v2.py` must agree about what a line means.
        sys.path.insert(0, str(Path(pv.__file__).resolve().parents[1]))
        from scripts.ci import policy_source
        for text in (PP, with_design(PP, DESIGN), with_design(PP, MEASURED)):
            (self.repo / pv.SUBMISSION).write_text(text)
            self.assertEqual(pv.submitted_readout(self.repo), policy_source.declared_readout(text))


    def test_the_hybrid_asks_for_the_readout_build_whatever_its_readout(self):
        # ForShor prints the HRS-PP-hybrid only with `--balanced --readout submitted`. Production change that would
        # fail this: routing a coherent hybrid to the ordinary build (Lean's flag rule then refuses it).
        hybrid = "def submittedComparator : Shor.ComparatorChoice := .hrsPPHybrid\n"
        for text in (with_design(PP, ENTRY + hybrid), with_design(PP, ENTRY + MEASURED + hybrid)):
            self.setUp()
            code, result, argv = self.run_pv(text)
            self.assertEqual((code, result["status"]), (0, "success"))
            self.assertIn("--qualify-readout", argv)
            self.assertTrue(pv.submitted_comparator(self.repo))
        self.setUp()
        (self.repo / pv.SUBMISSION).write_text(PP)
        self.assertFalse(pv.submitted_comparator(self.repo))

    def test_a_comparator_form_the_gate_refuses_refuses_before_anything_is_built(self):
        code, result, argv = self.run_pv(with_design(PP, "def submittedComparator : Shor.ComparatorChoice := .hrsPPHybrid\n  |> id\n"))
        self.assertEqual((code, result["status"]), (1, "failure"))
        self.assertEqual(result["checks"][-1]["name"], "policy-source")
        self.assertIn("submittedComparator", result["checks"][-1]["details"])
        self.assertIsNone(argv, "no build was started")

    def test_a_declared_phase_leaf_asks_for_the_readout_build_whatever_its_readout(self):
        # ForShor prints a PhaseProduct leaf (and the uniform leaf's catalyticB2 selector) only with `--balanced --readout
        # submitted`. Production change that would fail this: routing a coherent leaf submission to the ordinary build.
        for value in (".rotations .fallback", ".rotations .direct", ".uniform", ".cma ⟨25, 5, by decide, by decide, by decide⟩",
                      ".cma ⟨25, 5, by decide, by decide, by decide⟩ (some 24) .mixedFallback"):
            leaf = f"def submittedPhaseLeaf : Shor.PhaseLeaf := {value}\n"
            # the uniform leaf is catalyticB2; a design beside it names an entry like any design (freeing:b2-lift)
            for text in (with_design(PP, leaf), with_design(PP, ENTRY + MEASURED + leaf)):
                self.setUp()
                code, result, argv = self.run_pv(text)
                self.assertEqual((code, result["status"]), (0, "success"), value)
                self.assertIn("--qualify-readout", argv, value)
                self.assertTrue(pv.submitted_phase_leaf(self.repo))
        # the explicit default prints nothing and takes the build an omitted leaf takes
        self.setUp()
        code, result, argv = self.run_pv(with_design(PP, "def submittedPhaseLeaf : Shor.PhaseLeaf := .rotations .rossSelinger\n"))
        self.assertEqual((code, result["status"]), (0, "success"))
        self.assertNotIn("--qualify-readout", argv)
        self.assertFalse(pv.submitted_phase_leaf(self.repo))

    def test_a_shave_driver_asks_for_the_readout_build_whatever_its_readout(self):
        # COMPAT #18: the intake reads a driver only on the readout route's build, so J5's coherent driver under `.shave`
        # takes `--qualify-readout`; `.grow` is not routed here (its command is unchanged).
        shave = "def submittedOverflow : Shor.OverflowMode := .shave\n"
        drv = "def submittedAqftDriver : Shor.AqftDriver := { scratch := .arithmeticCT 40 }\n"
        from unittest import mock
        from scripts.ci import policy_source as ps
        with mock.patch.object(ps, "shave_boards", lambda: frozenset({"pp", "full", "ptp"})), mock.patch.object(ps, "plain_shave_only", lambda: False):
            for text, want in ((with_design(PP, drv + shave), True), (with_design(PP, drv), False),
                               (with_design(PP, "def submittedAqftDriver : Shor.AqftDriver := { }\n" + shave), False),
                               (with_design(PP, shave), False)):
                (self.repo / pv.SUBMISSION).write_text(text)
                self.assertEqual(pv.submitted_shave_aqft(self.repo), want, text)

    def test_a_leaf_form_the_gate_refuses_refuses_before_anything_is_built(self):
        # Fails if the verifier picks a build for a leaf it cannot read: rest without maxLeafBits, the leaf beside
        # catalyticB2, a second declaration.
        for text, anchor in (
                ("def submittedPhaseLeaf : Shor.PhaseLeaf := .cma ⟨25, 5, by decide, by decide, by decide⟩ .fallback\n", "R:leaf-rest"),
                ("def submittedPhaseLeaf : Shor.PhaseLeaf := .uniform\n"
                 "def submittedPrimitive : Shor.PrimitiveSynthesis := .catalyticB2\n", "R:leaf-twice"),
                ("def submittedPhaseLeaf : Shor.PhaseLeaf := .uniform\ndef submittedPhaseLeaf : Shor.PhaseLeaf := .uniform\n",
                 "submittedPhaseLeaf")):
            self.setUp()
            code, result, argv = self.run_pv(with_design(PP, text))
            self.assertEqual((code, result["status"]), (1, "failure"))
            self.assertEqual(result["checks"][-1]["name"], "policy-source")
            self.assertIn(anchor, result["checks"][-1]["details"])
            self.assertIsNone(argv, "no build was started")

    def test_a_comparator_declared_twice_refuses_before_anything_is_built(self):
        # the double-declaration audit. Fails if the verifier builds a file that declares the scratch default and the hybrid together.
        twice = ("def submittedComparator : Shor.ComparatorChoice := .scratch\n"
                 "def submittedComparator : Shor.ComparatorChoice := .hrsPPHybrid\n")
        code, result, argv = self.run_pv(with_design(PP, twice))
        self.assertEqual((code, result["status"]), (1, "failure"))
        self.assertEqual(result["checks"][-1]["name"], "policy-source")
        self.assertIn("`submittedComparator` is declared twice", result["checks"][-1]["details"])
        self.assertIsNone(argv, "no build was started")

    def test_the_full_board_primitive_asks_for_the_readout_build_whatever_its_readout(self):
        # catalyticB2 is priced only on the readout route's build, and adaptiveB3 is refused there by name. Production
        # change that would fail this: selecting the flag only for the semiclassical readout, a comparator or a coherent
        # design, so that a coherent catalyticB2 policy is refused at intake while the same tables on a tree publish.
        # catalyticB2 beside an order-finding design is built like any design that names its entry (freeing:b2-lift), so
        # the measured readout is asked for beside it too.
        omitted = self.run_pv(PP)[2]
        for line, texts in ((B2, (with_design(PP, B2), with_design(PP, DESIGN + B2), with_design(PP, ENTRY + MEASURED + B2))),
                            (B3, (with_design(PP, B3), with_design(PP, DESIGN + B3), with_design(PP, ENTRY + MEASURED + B3)))):
            for text in texts:
                self.setUp()
                code, result, argv = self.run_pv(text)
                self.assertEqual((code, result["status"]), (0, "success"))
                self.assertEqual(argv, omitted + ["--qualify-readout"], text)
                self.assertTrue(pv.submitted_full_board_primitive(self.repo))

    def test_catalytic_b2_beside_an_order_finding_design_is_read_like_any_design(self):
        # freeing:b2-lift. Fails if a design with catalyticB2 (or the uniform leaf) is refused lexically for that primitive alone: it names its
        # entry like any design (R:pp-input-missing without one, and the entry without a design is still R:pp-input-unused), is built, and the
        # entry's own primitive is compared where the entry is read (R:pp-input-kind, at the verify job and at the archive).
        uniform = "def submittedPhaseLeaf : Shor.PhaseLeaf := .uniform\n"
        for text in (with_design(PP, MEASURED + B2), with_design(PP, MEASURED + uniform)):
            self.setUp()
            code, result, argv = self.run_pv(text)
            self.assertEqual((code, result["status"], result["checks"][-1]["name"]), (1, "failure", "pp-input"), text)
            self.assertIn("R:pp-input-missing", result["checks"][-1]["details"])
            self.assertNotIn("R:pp-input-full-primitive", result["checks"][-1]["details"])
            self.assertIsNone(argv, "no build was started")
        for text in (with_design(PP, ENTRY + MEASURED + B2), with_design(PP, ENTRY + MEASURED + uniform)):
            self.setUp()
            code, result, argv = self.run_pv(text)
            self.assertEqual((code, result["status"]), (0, "success"), text)
            self.assertIn("--qualify-readout", argv, text)
        for text in (with_design(PP, ENTRY + B2), with_design(PP, ENTRY + uniform)):     # the entry beside the primitive and no design
            self.setUp()
            code, result, argv = self.run_pv(text)
            self.assertEqual((code, result["status"], result["checks"][-1]["name"]), (1, "failure", "pp-input"), text)
            self.assertIn("R:pp-input-unused", result["checks"][-1]["details"])

    def test_a_phase_product_entry_without_an_order_finding_design_refuses_before_anything_is_built(self):
        for text in (with_design(PP, ENTRY), with_design(PP, ENTRY + DESIGN), with_design(PP, ENTRY + B2)):
            self.setUp()
            code, result, argv = self.run_pv(text)
            self.assertEqual((code, result["status"], result["checks"][-1]["name"]), (1, "failure", "pp-input"), text)
            self.assertTrue(result["checks"][-1]["details"].startswith(pv.VERDICT_PREFIX))
            self.assertIn("R:pp-input-unused", result["checks"][-1]["details"])
            self.assertIsNone(argv, "no build was started")

    def test_an_order_finding_design_without_a_phase_product_entry_refuses_before_anything_is_built(self):
        # Fails if the rule that an order-finding design takes a PhaseProduct-board entry is left to the publish job
        # alone: the participant would wait for a whole Lean build to learn it. A PhaseProduct-row option (a leaf, the
        # full-board primitive) needs no entry.
        hybrid = "def submittedComparator : Shor.ComparatorChoice := .hrsPPHybrid\n"
        driver = "def submittedAqftDriver : Shor.AqftDriver := { work := .classic 5 }\n"
        for text in (with_design(PP, MEASURED), with_design(PP, hybrid), with_design(PP, MEASURED + hybrid), with_design(PP, driver)):
            self.setUp()
            code, result, argv = self.run_pv(text)
            self.assertEqual((code, result["status"]), (1, "failure"))
            self.assertEqual(result["checks"][-1]["name"], "pp-input")
            self.assertTrue(result["checks"][-1]["details"].startswith(pv.VERDICT_PREFIX))
            self.assertIn("R:pp-input-missing", result["checks"][-1]["details"])
            self.assertIsNone(argv, "no build was started")
        for text in (with_design(PP, B2), with_design(PP, "def submittedPhaseLeaf : Shor.PhaseLeaf := .uniform\n")):
            self.setUp()
            self.assertEqual(self.run_pv(text)[:2][0], 0, text)

    def test_a_phase_product_entry_not_in_its_one_form_refuses_before_anything_is_built(self):
        for bad in ('def phaseProductEntry : String := "' + "AB" * 20 + '"\n', ENTRY + ENTRY):
            self.setUp()
            code, result, argv = self.run_pv(with_design(PP, bad + MEASURED))
            self.assertEqual((code, result["status"]), (1, "failure"))
            self.assertEqual(result["checks"][-1]["name"], "policy-source")
            self.assertIn("phaseProductEntry is not accepted as written", result["checks"][-1]["details"])
            self.assertIsNone(argv, "no build was started")

    def test_a_fetched_phase_product_entry_is_handed_to_the_intake(self):
        # Fails if the bundle the job fetched (`scripts/ci/pp_entry.py fetch`) never reaches the intake, which then runs
        # the mirror again for a policy the PhaseProduct entry already holds evidence for.
        fetched = self.tmp / "pp-entry"
        fetched.mkdir()
        (fetched / "lookup.json").write_text("{}")
        (self.repo / pv.SUBMISSION).write_text(with_design(PP, ENTRY + MEASURED))
        pv.run(self.repo, self.out, get_changed_files=lambda repo: (True, [pv.SUBMISSION], "Compared base...head."),
               env={"FORSHOR_TREE": str(self.tmp / "forshor"), "PP_ENTRY_DIR": str(fetched)},
               intake=stub(self.tmp, {"verified": True, "policy": {"digest": "a" * 64, "mode": "PhaseProduct", "bands": 1, "forshorPolicy": True}}))
        argv = json.loads((self.repo / "args.json").read_text())
        self.assertEqual(argv[argv.index("--pp-entry") + 1], str(fetched))
        self.assertEqual(pv.pp_entry_args({"PP_ENTRY_DIR": str(self.tmp / "nothing")}), [], "no lookup: the command it always ran")
        self.assertEqual(pv.pp_entry_args({}), [])

    def test_a_primitive_off_its_shipped_form_takes_the_build_it_always_did(self):
        # Production change that would fail this: recognising `submittedPrimitive` by its token, which would send the
        # default, a mis-shaped or a misplaced declaration down another build instead of the intake's standing refusal.
        omitted = self.run_pv(PP)[2]
        for text in (with_design(PP, "def submittedPrimitive : Shor.PrimitiveSynthesis := .rossSelinger\n"),
                     with_design(PP, "  " + B2), with_design(PP, "private " + B2), with_design(PP, B2 + B2),
                     with_design(PP, "def submittedPrimitive : Shor.PrimitiveSynthesis :=\n  .catalyticB2\n"),
                     with_design(PP, "-- " + B2), PP + B2):
            self.setUp()
            self.assertEqual(self.run_pv(text)[2], omitted, text)
            self.assertFalse(pv.submitted_full_board_primitive(self.repo), text)

    # freeing:F3 begin
    def test_a_phase_triple_product_catalytic_b2_takes_the_readout_build(self):
        # Row F3: a PhaseTripleProduct file that declares `.catalyticB2` is verified and published (ptp_primitive_overlay), and
        # the intake prices the primitive only on the readout route's build, as for a PhaseProduct file. Production change that
        # would fail this: recognising the declaration only inside a PhaseProduct namespace (the PTP file would reach the intake
        # without the readout build and be refused there).
        omitted = self.run_pv(PTP)[2]
        self.setUp()
        code, result, argv = self.run_pv(with_design(PTP, B2))
        self.assertEqual((code, result["status"]), (0, "success"))
        self.assertEqual(argv, omitted + ["--qualify-readout"])
        self.assertTrue(pv.submitted_full_board_primitive(self.repo))
    # freeing:F3 end

    def test_the_primitive_recogniser_is_the_intakes(self):
        # Fails if the verifier job and the intake disagree about which line declares the full-board primitive.
        sys.path.insert(0, str(Path(pv.__file__).resolve().parents[1] / "evaluation"))
        import intake_v2
        for text in (PP, with_design(PP, B2), with_design(PP, "  " + B2), PP + B2, with_design(PP, MEASURED + B2)):
            (self.repo / pv.SUBMISSION).write_text(text)
            self.assertEqual(pv.submitted_full_board_primitive(self.repo), intake_v2.full_board_primitive_declared(text) is not None)
        (self.repo / pv.SUBMISSION).write_text(with_design(PP, B3))
        self.assertTrue(pv.submitted_full_board_primitive(self.repo))
        with self.assertRaises(intake_v2.Refused) as caught:
            intake_v2.full_board_primitive_declared(with_design(PP, B3))
        self.assertTrue(caught.exception.reason.startswith("R:exclusive:"))


class EveryCheckHasAFault(unittest.TestCase):
    """Audit: every failing check this module writes is a verdict (it starts with VERDICT_PREFIX, because the submission's own content is positively at fault) or a
    stop (it starts with the sentence of its class, at index 0). The one exception is a verdict of `changed files`, which starts with a fixed sentence of the verifier
    that the consumers recognise at the start of the detail."""

    setUp, tearDown, write, run_pv = PolicyVerifier.setUp, PolicyVerifier.tearDown, PolicyVerifier.write, PolicyVerifier.run_pv
    CHANGED_FILES_VERDICTS = ("only TableGeneration/Submission/Policy.lean", "a submission needs a policy")

    def failing(self, **kw):
        code, result = self.run_pv(**kw)
        self.assertEqual(code, 1, result["checks"])
        return [c for c in result["checks"] if c["status"] != "success"][-1]

    def assertFault(self, check, fault):
        start = pv.FAULT_SENTENCES[fault]
        self.assertTrue(check["details"].startswith(start), (check["name"], check["details"]))
        if fault == "verdict":
            self.assertFalse(check["details"][len(start):].startswith(pv.NOT_A_VERDICT))

    def test_changed_files(self):
        self.write(PP)
        check = self.failing(ok=False)
        self.assertEqual(check["name"], "changed files")
        self.assertFault(check, "tool")
        for files in ([pv.SUBMISSION, "other.txt"], [pv.SUMMARY]):
            check = self.failing(files=files)
            self.assertTrue(check["details"].startswith(self.CHANGED_FILES_VERDICTS), check)

    def test_summary(self):
        self.write(PP)
        (self.repo / pv.SUMMARY).write_bytes(b"a\x00b")
        check = self.failing(files=[pv.SUBMISSION, pv.SUMMARY])
        self.assertEqual(check["name"], "summary")
        self.assertFault(check, "verdict")
        (self.repo / pv.SUMMARY).unlink()
        check = self.failing(files=[pv.SUBMISSION, pv.SUMMARY])
        self.assertEqual(check["name"], "summary")
        self.assertFault(check, "verdict")

    def test_an_unprepared_environment_is_a_tool_stop_on_both_routes(self):
        for text in (PP, "namespace TreePolicySubmission\nend TreePolicySubmission\n"):
            self.write(text)
            check = self.failing(env={})
            self.assertEqual(check["name"], "trees")
            self.assertFault(check, "tool")

    def test_policy_source(self):
        self.write(PP)
        with patch.object(pv, "submitted_readout", side_effect=ValueError("an unrecognised declaration")):
            check = self.failing()
        self.assertEqual(check["name"], "policy-source")
        self.assertFault(check, "verdict")
        with patch.object(pv, "submitted_readout", side_effect=OSError("input/output error")):
            check = self.failing()
        self.assertEqual(check["name"], "verification")
        self.assertFault(check, "tool")
        self.assertIn("stage policy-source", check["details"])

    def test_the_band_route(self):
        self.write(PP)
        for outcome, name, fault in (({"refused": True, "stage": "lexical", "reason": "x"}, "lexical", "verdict"),
                                     ({"failed": True, "stage": "memory", "error": "memory: x. This is not a verdict on the policy."}, "memory", "limit"),
                                     ({"failed": True, "stage": "timeout", "error": "timeout: x"}, "timeout", "limit"),
                                     ({"failed": True, "error": "OSError: x"}, "verification", "tool"),
                                     ({"verified": True}, "verification", "tool")):             # success without a policy or a receipt
            check = self.failing(outcome=outcome)
            self.assertEqual(check["name"], name, outcome)
            self.assertFault(check, fault)
        check = self.failing(outcome={"failed": True, "stage": "memory", "error": "memory: x. This is not a verdict on the policy."})
        self.assertEqual(check["details"].count("not a verdict on the policy"), 1, "the sentence is not repeated")

    def test_the_tree_route_with_a_summary_that_the_verification_does_not_carry(self):
        (self.repo / pv.SUBMISSION).write_text("namespace TreePolicySubmission\nend TreePolicySubmission\n")
        (self.repo / pv.SUMMARY).write_text("hello\n")
        script = self.tmp / "wrong.py"
        script.write_text("import json, sys\n"
                          "a = sys.argv\n"
                          "open(a[a.index('--out') + 1], 'w').write(json.dumps({'verified': True, 'status': 'success', 'claim': {}}))\n"
                          "open(a[a.index('--verification-out') + 1], 'w').write(json.dumps({'digest': 'd', 'summarySha256': 'x', 'printed': {'raw': {'bands': []}}}))\n")
        wrapper = self.tmp / "wrong.sh"
        wrapper.write_text(f"#!/bin/sh\nshift 2\nexec {sys.executable} {script} \"$@\"\n")
        wrapper.chmod(0o755)
        check = self.failing(files=[pv.SUBMISSION, pv.SUMMARY], env={"FORSHOR_TREE": str(self.tmp / "forshor"), "ENGINE_PYTHON": str(wrapper)})
        self.assertEqual(check["name"], "verification", "never `tree`: a check of that name with no sentence reads as a rejection")
        self.assertFault(check, "tool")
        self.assertIn("does not carry the summary that was checked", check["details"])
        self.assertIn("stage tree", check["details"])


class RefusalDetails(unittest.TestCase):
    """The multi-cause audit: the check keeps every cause of a multi-cause build failure, and every other refusal as before."""

    LOG = Path(__file__).resolve().parents[1] / "evaluation/export_v2/pytests/data/three_causes_forshor.log.gz"

    def test_the_constants_and_the_cause_rule_are_the_intakes(self):
        # Fails if the copy here drifts from `evaluation/intake_v2.py`.
        sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "evaluation"))
        import intake_v2
        self.assertEqual((pv.BUILD_FAILED, pv.MULTI_CAUSE_CHARS), (intake_v2.BUILD_FAILED, intake_v2.MULTI_CAUSE_CHARS))
        lines = ["error: a.lean:1:1: x", "error: build failed", "error: b.lean:2:2: 'y' is not kernel-checked.", "info: error"]
        self.assertEqual(pv.lean_causes(lines), intake_v2.lean_causes(lines))

    def test_a_three_cause_build_failure_is_reported_whole(self):
        # Fails if `refusal_details` cuts the intake's multi-cause refusal at 900 characters again.
        import gzip
        sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "evaluation"))
        import intake_v2
        reason = intake_v2.BUILD_FAILED + intake_v2.lean_build_errors(gzip.decompress(self.LOG.read_bytes()).decode())
        self.assertGreater(len(reason), 900)
        self.assertEqual(pv.refusal_details(reason), reason)
        self.assertIn("(Shor.OptIn.scaledRouteNeedsCatalytic): ", pv.refusal_details(reason))

    def test_every_other_refusal_is_cut_as_before(self):
        # Fails if a single-cause build failure, or any other refusal, is no longer cut at 900 characters.
        one = pv.BUILD_FAILED + "error: X.lean:1:1: " + "a long cause " * 100 + "\nerror: build failed"
        other = "format: " + "y" * 2000
        for reason in (one, other):
            self.assertEqual(pv.refusal_details(reason), reason[:900])


class FaultWording(unittest.TestCase):
    """The words of each fault class (`policy_verifier.FAULT_SENTENCES`), their position, and what a participant's text can and cannot do to them."""

    PHRASES = ["excessive memory consumption detected", "killed: memory 12.04 GB > cap 12.0 GB", "killed: timeout 900 s", "maximum recursion depth has been reached",
               "error: Lean exited with code 137", pv.NOT_A_VERDICT + "time limit reached", pv.NOT_A_VERDICT + "memory limit (16384 MB) reached",
               pv.TOOL_FAILED + "x", pv.DETERMINISTIC_NOTE, pv.NOT_A_VERDICT + pv.DETERMINISTIC_NOTE]

    def check(self, **got):
        return pv.tree_stop_check({"status": "x", "stage": "widths", "detail": "d", **got})

    def test_each_fault_has_its_check_name_and_its_sentence_at_index_zero(self):
        for got, name, start in (({"fault": "limit", "check": "memory", "detail": "memory limit (16384 MB) reached while checking"}, "memory", pv.NOT_A_VERDICT),
                                 ({"fault": "limit", "check": "timeout", "detail": "time limit reached while checking"}, "timeout", pv.NOT_A_VERDICT),
                                 ({"fault": "tool", "check": "verification", "detail": "stage setup: x"}, "verification", pv.TOOL_FAILED),
                                 ({"fault": "deterministic", "check": "verification", "detail": "stage mirror: x"}, "verification",
                                  pv.NOT_A_VERDICT + pv.DETERMINISTIC_NOTE),
                                 ({"fault": "verdict", "refused": True, "detail": "line 3: unsolved goals"}, "widths", pv.VERDICT_PREFIX)):
            check = self.check(**got)
            self.assertEqual((check["name"], check["status"]), (name, "failure"), got)
            self.assertTrue(check["details"].startswith(start), check["details"])
            self.assertTrue(check["details"].endswith(got["detail"]))
        self.assertEqual(set(pv.FAULT_SENTENCES), {"limit", "tool", "deterministic", "verdict"})

    def test_the_deterministic_note_sits_right_after_the_sentence_and_starts_a_marker(self):
        self.assertTrue(pv.DETERMINISTIC_NOTE.strip().startswith("[deterministic: "))
        self.assertEqual(pv.FAULT_SENTENCES["deterministic"], pv.NOT_A_VERDICT + pv.DETERMINISTIC_NOTE)
        sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "evaluation"))
        from tree_route import verify
        self.assertEqual(verify.DETERMINISTIC_NOTE, pv.DETERMINISTIC_NOTE)

    def test_a_refusal_whose_text_is_one_of_our_sentences_is_still_a_rejection_that_starts_with_our_prefix(self):
        for phrase in self.PHRASES:
            for lead in ("", "error: ", "type mismatch\n"):
                check = self.check(fault="verdict", refused=True, detail=lead + phrase)
                self.assertTrue(check["details"].startswith(pv.VERDICT_PREFIX), phrase)
                self.assertFalse(check["details"].startswith((pv.NOT_A_VERDICT, pv.TOOL_FAILED)), phrase)
                self.assertEqual(check["name"], "widths")

    def test_a_stop_keeps_its_sentence_first_whatever_follows_and_however_long(self):
        for fault, check in (("tool", "verification"), ("deterministic", "verification"), ("limit", "memory")):
            for detail in [*self.PHRASES, "x" * 5000]:
                got = self.check(fault=fault, check=check, detail=detail)
                self.assertTrue(got["details"].startswith(pv.FAULT_SENTENCES[fault]), (fault, detail[:40]))
                self.assertLessEqual(len(got["details"]), len(pv.FAULT_SENTENCES[fault]) + pv.DETAIL_CHARS)

    def test_a_result_without_a_fault_key_is_read_by_its_refused_flag_and_its_check(self):
        self.assertEqual(pv.tree_fault({"refused": True}), "verdict")
        self.assertEqual(pv.tree_fault({"check": "memory"}), "limit")
        self.assertEqual(pv.tree_fault({"check": "timeout"}), "limit")
        self.assertEqual(pv.tree_fault({"check": "verification"}), "tool")
        self.assertEqual(pv.tree_fault({"deterministic": True}), "deterministic")
        self.assertEqual(pv.tree_fault({"fault": "nonsense", "refused": True}), "verdict", "an unknown class is never trusted over the flag")

    def engine(self, tmp, body):
        script = tmp / "stub.py"
        script.write_text("import json, sys\nout = sys.argv[sys.argv.index('--out') + 1]\n" + body)
        wrapper = tmp / "stub.sh"
        wrapper.write_text(f"#!/bin/sh\nshift 2\nexec {sys.executable} {script} \"$@\"\n")
        wrapper.chmod(0o755)
        return wrapper

    def tree_check(self, body):
        import tempfile
        with tempfile.TemporaryDirectory() as raw:
            tmp = Path(raw)
            repo, out, forshor = tmp / "repo", tmp / "out", tmp / "forshor"
            for directory in (repo / "TableGeneration" / "Submission", out, forshor):
                directory.mkdir(parents=True)
            (repo / pv.SUBMISSION).write_text("namespace TreePolicySubmission\nend TreePolicySubmission\n")
            checks = []
            policy = pv._run_tree(repo, out, {"FORSHOR_TREE": str(forshor), "ENGINE_PYTHON": str(self.engine(tmp, body))}, checks, 0)
            return policy, checks

    def test_a_tree_check_that_leaves_no_usable_result_is_a_tool_failure_naming_how_it_ended(self):
        for body, ended in (("raise SystemExit(3)\n", "it exited with status 3"),
                            ("import os, signal\nos.kill(os.getpid(), signal.SIGKILL)\n", "it was killed by signal 9"),
                            ("open(out, 'w').write('[1, 2]')\n", "it exited with status 0"),
                            ("open(out, 'w').write('{broken')\n", "it exited with status 0")):
            policy, checks = self.tree_check(body)
            self.assertIsNone(policy)
            self.assertEqual(checks[-1]["name"], "verification")
            self.assertTrue(checks[-1]["details"].startswith(pv.TOOL_FAILED), checks[-1]["details"])
            self.assertIn(ended, checks[-1]["details"])

    def test_a_tree_check_that_claims_success_without_a_verification_or_with_a_failed_exit_is_not_a_success(self):
        policy, checks = self.tree_check("open(out, 'w').write(json.dumps({'verified': True, 'status': 'success'}))\n")
        self.assertIsNone(policy)
        self.assertTrue(checks[-1]["details"].startswith(pv.TOOL_FAILED) and "wrote no verification" in checks[-1]["details"])
        policy, checks = self.tree_check("open(out, 'w').write(json.dumps({'verified': True, 'status': 'success'}))\nraise SystemExit(2)\n")
        self.assertIsNone(policy)
        self.assertTrue(checks[-1]["details"].startswith(pv.TOOL_FAILED) and "exited with status 2" in checks[-1]["details"])

    def test_a_refusal_of_the_band_route_starts_with_the_rejection_prefix(self):
        with tempfile.TemporaryDirectory() as raw:
            tmp = Path(raw)
            (tmp / "repo").mkdir()
            (tmp / "forshor").mkdir()
            (tmp / "repo" / "TableGeneration" / "Submission").mkdir(parents=True)
            (tmp / "repo" / pv.SUBMISSION).write_text(PP)
            out = tmp / "out"
            code = pv.run(tmp / "repo", out, get_changed_files=lambda _: (True, [pv.SUBMISSION], "Compared base...head."), env={"FORSHOR_TREE": str(tmp / "forshor")},
                          intake=[*stub(tmp, {"refused": True, "stage": "lexical", "reason": pv.NOT_A_VERDICT + "looks like a stop"})])
            result = json.loads((out / "table-generation-submission-result.json").read_text())
            self.assertEqual(code, 1)
            self.assertEqual(result["checks"][-1]["name"], "lexical")
            self.assertEqual(result["checks"][-1]["details"], pv.VERDICT_PREFIX + pv.NOT_A_VERDICT + "looks like a stop")


if __name__ == "__main__":
    unittest.main()

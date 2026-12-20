"""Text and execution checks for the policy cache/setup workflow changes: restore-keys are consumer-only, no cache `path:` or key formula
moved, the STO build is skipped only for a tree submission and only when every doubt resolves to 'build', and none of the new files is a
verification-identity or cache-key input. Stdlib only (no YAML parser): the workflow files are read as text, like test_workflow_security."""
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import textwrap
import unittest

from policy_environment import cache_keys
from verification_identity import INPUTS

ROOT = Path(__file__).resolve().parents[2]
ACTION = (ROOT / ".github/actions/policy-lean-environment/action.yml").read_text(encoding="utf-8")
SUBMISSION = (ROOT / ".github/workflows/table-generation-submission.yml").read_text(encoding="utf-8")
WARM = (ROOT / ".github/workflows/policy-build-cache.yml").read_text(encoding="utf-8")
BACKUP = (ROOT / ".github/workflows/policy-build-cache-backup.yml").read_text(encoding="utf-8")


def code(text):
    return re.sub(r"(?m)^\s*#.*$", "", text)


def action_step(id_or_name):
    """One step of the composite action, from its first line to the next `    - `."""
    parts = re.split(r"(?m)^(?=    - )", ACTION)
    found = [p for p in parts if re.search(rf"^    - (?:id|name): {re.escape(id_or_name)}\n", p)]
    assert len(found) == 1, id_or_name
    return found[0]


def evaluate(expression, save_cache, os_name="Linux", arch="X64"):
    """Evaluate the `${{ a != 'true' && format(...) || '' }}` form the restore-keys use."""
    inner = re.fullmatch(r"\$\{\{\s*(.*?)\s*\}\}", expression).group(1)
    python = inner.replace("&&", " and ").replace("||", " or ")
    python = python.replace("inputs.save-cache", repr(save_cache)).replace("runner.os", repr(os_name)).replace("runner.arch", repr(arch))
    return eval(python, {"__builtins__": {}}, {"format": lambda template, *args: template.format(*args)})


class RestoreKeyTests(unittest.TestCase):
    def test_restore_keys_are_consumer_only_and_prefix_matches_key(self):
        for step_id, prefix in (("forshor", "policy-forshor-v2-"), ("sto", "policy-sto-v2-")):
            step = action_step(step_id)
            key = re.search(r"(?m)^        key: (.+)$", step).group(1)
            expression = re.search(r"(?m)^        restore-keys: (.+)$", step).group(1)
            self.assertIn("inputs.save-cache != 'true'", expression)
            # The warm job (save-cache 'true') never falls back; consumers fall back to the same OS and architecture only.
            self.assertEqual(evaluate(expression, "true"), "")
            for consumer in ("false", ""):
                fallback = evaluate(expression, consumer)
                self.assertEqual(fallback, f"{prefix}Linux-X64-")
                self.assertTrue(key.replace("${{ runner.os }}", "Linux").replace("${{ runner.arch }}", "X64").startswith(fallback))
            self.assertNotIn("python", expression)

    def test_only_the_warm_workflows_save_and_only_they_pass_save_cache(self):
        self.assertRegex(WARM, r"policy-lean-environment\n\s+with:\n(?:\s+#.*\n)*\s+save-cache: 'true'")
        consumer = SUBMISSION.split("name: Prepare policy Lean checkers")[1].split("      # Restore the build cache")[0]
        self.assertNotIn("save-cache", consumer)

    def test_cache_paths_and_save_conditions_are_unchanged(self):
        paths = re.findall(r"(?m)^        path: (.+)$", ACTION)
        self.assertEqual(paths, ["policy-forshor", "policy-forshor/.lake", "verifier/.lake", "policy-forshor/.lake", "verifier/.lake"])
        for save in ("Save trusted ForShor cache", "Save trusted STO cache"):
            step = action_step(save)
            self.assertIn("inputs.save-cache == 'true'", step)
            self.assertIn("github.ref == 'refs/heads/main'", step)
            self.assertIn("github.event_name != 'pull_request'", step)
            self.assertIn("actions/cache/save@", step)
        for text in (ACTION, SUBMISSION, WARM, BACKUP):
            self.assertNotRegex(code(text), r"actions:\s*write")

    def test_the_cache_key_formulas_are_unchanged(self):
        self.assertIn("key: policy-forshor-v2-${{ runner.os }}-${{ runner.arch }}-${{ steps.config.outputs.forshor_hash }}", ACTION)
        self.assertIn("key: policy-sto-v2-${{ runner.os }}-${{ runner.arch }}-${{ steps.config.outputs.sto_hash }}", ACTION)

    def test_cache_hashes_of_a_fixed_tree_are_unchanged(self):
        """Golden values computed with the code of forshor-submissions d8dd031: a changed hash would empty both caches."""
        config = {"forshor": {"repo": "https://github.com/VerifiedQC/ForShor", "ref": "a" * 40}, "sto": {"repo": "self"},
                  "sto_build": ["TableGeneration.X"], "forshor_build": ["PolicySubmission", "forshor_policy_submission"]}
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for name, text in (("TableGeneration/A.lean", "a"), ("TableGeneration.lean", "b"), ("lean-toolchain", "leanprover/lean4:v4.36.0-rc1\n"),
                               ("lakefile.lean", "c"), ("lake-manifest.json", "{}"), ("evaluation/policy-trees.json", json.dumps(config))):
                (root / name).parent.mkdir(parents=True, exist_ok=True)
                (root / name).write_text(text)
            subprocess.run(["git", "init", "-q", directory], check=True)
            subprocess.run(["git", "-C", directory, "add", "."], check=True)
            subprocess.run(["git", "-C", directory, "-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-qm", "x"], check=True)
            keys = cache_keys(root)
        self.assertEqual(keys["forshor_ref"], "a" * 40)
        self.assertEqual(keys["forshor_hash"], hashlib.sha256(json.dumps([config["forshor"], config["forshor_build"]], sort_keys=True).encode()).hexdigest())
        self.assertEqual(keys["forshor_hash"], "0ee58f57ad436641a29278ec7f84ca9262a3d7c986b0072929fa1dbc61a5cb76")
        self.assertEqual(keys["sto_hash"], "75d5f5fbb60e8ae4e0af7d91fc87ef9c629541602e8fa57b6eed12b8ae494292")


class StoSkipTests(unittest.TestCase):
    def test_sto_restore_build_and_save_are_conditional_and_default_to_building(self):
        self.assertRegex(ACTION, r"(?ms)^  build-sto:\n.*?default: 'true'")
        self.assertIn("if: inputs.build-sto != 'false'", action_step("sto"))
        self.assertIn("inputs.build-sto != 'false'", action_step("Save trusted STO cache"))
        self.assertNotIn("build-sto", action_step("Save trusted ForShor cache"))
        self.assertNotIn("build-sto", action_step("forshor"))
        build = action_step("Build the trusted checkers")
        self.assertIn("POLICY_BUILD_STO: ${{ inputs.build-sto }}", build)
        self.assertEqual(len(re.findall(r"--skip-sto", build)), 1)
        self.assertIn('if [ "$POLICY_BUILD_STO" = false ]; then', build)

    def test_the_submission_workflow_skips_sto_only_for_tree_and_windowed_routes(self):
        step = SUBMISSION.split("name: Prepare policy Lean checkers")[1].split("      # Restore the build cache")[0]
        self.assertIn("if: steps.format.outputs.kind == 'policy' || steps.format.outputs.kind == 'windowed'", step)
        self.assertIn("build-sto: ${{ steps.format.outputs.route != 'tree' && steps.format.outputs.route != 'windowed' }}", step)
        self.assertNotIn("forshor-ssh-key", step)
        for warm in (WARM, BACKUP):
            self.assertNotIn("build-sto", warm)

    def _route(self, policy_text, result=None, verifier=ROOT):
        """Run the shipped "Select the verified submission format" script in a scratch workspace and return its outputs."""
        step = SUBMISSION.split("- name: Select the verified submission format")[1].split("\n      - name:")[0]
        script = textwrap.dedent(re.search(r"<<'PYCODE'.*?\n(.*?)\n\s*PYCODE", step, re.S).group(1))
        with tempfile.TemporaryDirectory() as directory:
            workspace = Path(directory)
            (workspace / "verifier").symlink_to(verifier)
            (workspace / "submission/artifacts").mkdir(parents=True)
            (workspace / "submission/TableGeneration/Submission").mkdir(parents=True)
            if policy_text is not None:
                (workspace / "submission/TableGeneration/Submission/Policy.lean").write_bytes(policy_text)
            (workspace / "submission/artifacts/table-generation-submission-result.json").write_text(json.dumps(result or {"kind": "policy"}))
            done = subprocess.run([sys.executable, "-B", "-"], input=script, cwd=workspace, capture_output=True, text=True, env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"})
        self.assertEqual(done.returncode, 0, done.stderr)
        return dict(line.split("=", 1) for line in done.stdout.split())

    def test_route_is_tree_only_for_a_tree_namespace(self):
        self.assertEqual(self._route(b"import X\nnamespace TreePolicySubmission\ndef policy := 1\nend TreePolicySubmission\n"), {"kind": "policy", "route": "tree"})
        self.assertEqual(self._route(b"namespace PolicySubmission\nend PolicySubmission\n"), {"kind": "policy", "route": "band"})
        self.assertEqual(self._route(b"namespace PTPPolicySubmission\nend PTPPolicySubmission\n"), {"kind": "policy", "route": "band"})
        self.assertEqual(self._route(b"namespace WindowedSubmission\nend WindowedSubmission\n", {"kind": "windowed"}), {"kind": "windowed", "route": "windowed"})
        # a mention in a comment or string is not a namespace declaration (the verifier's own rule)
        self.assertEqual(self._route(b"-- namespace TreePolicySubmission\n")["route"], "band")
        # nor is a line of a block comment that begins with it, and a declaration after a block comment on its line is one
        self.assertEqual(self._route(b"/-\nnamespace TreePolicySubmission\n-/\nnamespace PolicySubmission\nend PolicySubmission\n")["route"], "band")
        self.assertEqual(self._route(b"/- x -/ namespace TreePolicySubmission\ndef policy := 1\nend TreePolicySubmission\n")["route"], "tree")

    def test_every_doubt_resolves_to_band(self):
        self.assertEqual(self._route(None)["route"], "band")                                # unreadable submission
        self.assertEqual(self._route(b"namespace TreePolicySubmission\n", {"kind": "table"}), {"kind": "table", "route": "band"})
        with tempfile.TemporaryDirectory() as old_verifier:                                  # a verifier without is_tree_file
            self.assertEqual(self._route(b"namespace TreePolicySubmission\n", verifier=old_verifier)["route"], "band")
        self.assertEqual(self._route(b"namespace TreePolicySubmission\n\xff\xfe")["route"], "tree")  # undecodable bytes: same rule as the verifier (errors=replace)


class NoIdentityOrCacheKeyInputTests(unittest.TestCase):
    CHANGED = ["scripts/ci/prepare_policy_runner.sh", "scripts/ci/prefetch_toolchain.sh", "scripts/ci/policy_environment.py",
               ".github/actions/policy-lean-environment/action.yml", ".github/workflows/table-generation-submission.yml",
               ".github/workflows/policy-build-cache.yml", "AGENTS.md", "docs/POLICY_CI.md"]

    def test_none_of_the_changed_files_is_a_verification_identity_input(self):
        for path in self.CHANGED:
            self.assertFalse(any(path == i or path.startswith(i + "/") for i in INPUTS), path)

    def test_none_of_the_changed_files_is_a_cache_key_input(self):
        pathspec = ["TableGeneration", "TableGeneration.lean", "lean-toolchain", "lakefile.lean", "lake-manifest.json", "evaluation/policy-trees.json"]
        source = (ROOT / "scripts/ci/policy_environment.py").read_text()
        for item in pathspec:
            self.assertIn(f'"{item}"', source)
        for path in self.CHANGED:
            self.assertFalse(any(path == i or path.startswith(i + "/") for i in pathspec), path)


if __name__ == "__main__":
    unittest.main()

"""The windowed artifact names one ForShor commit: subject (windowed.FORSHOR/TREE) == policy-trees.json forshor.ref
== the checkout the verifier compiles in (leanCheck.forshor)."""
from __future__ import annotations

import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "evaluation"))
sys.path.insert(0, str(ROOT / "scripts"))

from export_v2 import windowed  # noqa: E402
import policy_verifier as pv  # noqa: E402

SUBMISSION_DIR = ("ForShor", "ShorVerification", "Submission")
REAL_RUN = subprocess.run


def no_build(cmd, *args, **kwargs):
    # git (rev-parse via check_output) runs for real; the Lean build and the replay never run here.
    if cmd and cmd[0] == "git":
        return REAL_RUN(cmd, *args, **kwargs)
    raise OSError("build not run in this test")


def git(cwd, *args):
    return subprocess.check_output(["git", *args], cwd=cwd, text=True).strip()


class WindowedPin(unittest.TestCase):
    def test_the_reviewed_windowed_pin_is_the_operational_pin(self):
        # FAILS IF: policy-trees.json forshor.ref moves without windowed.FORSHOR (bump_wave1_pin.py / repin.sh move both).
        trees = json.loads((ROOT / "evaluation" / "policy-trees.json").read_text())
        self.assertEqual(windowed.FORSHOR, trees["forshor"]["ref"])
        self.assertRegex(windowed.TREE, r"^[0-9a-f]{40}$")

    def run_against(self, forshor, *, pinned):
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            key = d / "key"
            key.write_text("k" * 64)
            repo = d / "repo"
            (repo / pv.SUBMISSION).parent.mkdir(parents=True)
            (repo / pv.SUBMISSION).write_text("-- submitted\n")
            checks = []
            env = {"FORSHOR_TREE": str(forshor), "FORSHOR_WINDOWED_VERIFIER_KEY_FILE": str(key), "TABLE_GEN_HEAD_SHA": "a" * 40}
            pin = (git(forshor, "rev-parse", "HEAD"), git(forshor, "rev-parse", "HEAD^{tree}")) if pinned else (windowed.FORSHOR, windowed.TREE)
            with mock.patch.object(windowed, "FORSHOR", pin[0]), mock.patch.object(windowed, "TREE", pin[1]), \
                    mock.patch.object(pv.subprocess, "run", side_effect=no_build) as run:
                self.assertIsNone(pv._run_windowed(repo, d / "out", env, {"windows": 1}, checks))
            return checks, run

    def forshor_checkout(self, d):
        f = Path(d) / "forshor"
        sub = f.joinpath(*SUBMISSION_DIR)
        sub.mkdir(parents=True)
        (sub / "WindowedPolicyCheck.lean").write_text("-- check\n")
        (sub / "WindowedPolicyTemplate.lean").write_text("-- template\n")
        subprocess.run(["git", "init", "-q"], cwd=f, check=True)
        subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", "add", "-A"], cwd=f, check=True)
        subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "x"], cwd=f, check=True)
        return f

    def test_a_checkout_other_than_the_pin_is_refused_before_any_build(self):
        with tempfile.TemporaryDirectory() as d:
            checks, run = self.run_against(self.forshor_checkout(d), pinned=False)
        self.assertFalse([c for c in run.call_args_list if c.args[0][0] != "git"], "nothing is built in an unpinned checkout")
        self.assertEqual(len(checks), 1)
        self.assertIn("stage windowed-pin", json.dumps(checks[0]))
        self.assertIn("is not the pinned", json.dumps(checks[0]))

    def test_the_pinned_checkout_passes_the_pin_gate(self):
        # Negative control: at the pinned commit the gate is silent and the build step is reached (stubbed here).
        with tempfile.TemporaryDirectory() as d:
            checks, run = self.run_against(self.forshor_checkout(d), pinned=True)
        self.assertTrue([c for c in run.call_args_list if c.args[0][0] == "lake"], "the build step is reached")
        self.assertNotIn("windowed-pin", json.dumps(checks))


if __name__ == "__main__":
    unittest.main()

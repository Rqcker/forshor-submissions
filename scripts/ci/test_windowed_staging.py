"""Unit and integration tests for gated windowed intake (Step 2) and composable design selectors (Step 3)."""
from __future__ import annotations

from copy import deepcopy
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "evaluation"))

from export_v2 import windowed  # noqa: E402
from export_v2.canon import canonical_json  # noqa: E402
from harness import windowed_auth as wa  # noqa: E402
from scripts.ci import policy_source  # noqa: E402


def _make_policy(
    runs: str,
    *,
    pp: str | None = None,
    ptp: str | None = None,
    shifted_add: bool | None = None,
    synthesis: str | None = None,
    readout: str | None = None,
    extra_lines: tuple[str, ...] = (),
) -> str:
    lines = ["namespace WindowedSubmission", "", f"def submittedWindows : List (Nat × Nat) := [{runs}]"]
    if pp is not None:
        lines.append(f'def submittedPPProvider : String := "{pp}"')
    if ptp is not None:
        lines.append(f'def submittedPTPProvider : String := "{ptp}"')
    if shifted_add is not None:
        lines.append(f"def submittedShiftedAdd : Bool := {'true' if shifted_add else 'false'}")
    if synthesis is not None:
        lines.append(f'def submittedSynthesis : String := "{synthesis}"')
    if readout is not None:
        lines.append(f'def submittedReadout : String := "{readout}"')
    lines.extend(extra_lines)
    lines.extend(["", "end WindowedSubmission", ""])
    return "\n".join(lines)


SCHED_25_FIRST = "(1, 25), (15, 27), (141, 26)"
SCHED_152 = "(151, 27), (1, 19)"
SCHED_156 = "(40, 27), (116, 26)"
SCHED_158 = "(5, 27), (152, 26), (1, 9)"
SCHED_159 = "(121, 26), (38, 25)"
SCHED_256X16 = "(256, 16)"
SCHED_WIDTH8 = "(512, 8)"


class WindowedStagingTests(unittest.TestCase):
    def test_shipped_intake_state_decides_windowed_admission(self):
        state_doc = json.loads((ROOT / "scripts/ci/intake-state.json").read_text(encoding="utf-8"))
        # Wave 2 ships with Track 1 hosted intake paused for the cache warm; resuming it and opening windowing are later
        # one-line flips of this file. Either state is valid here; the shipped windowing state decides the refusal.
        self.assertIn(state_doc.get("state"), ("open", "paused"))
        if state_doc.get("state") != "open":
            self.assertTrue(str(state_doc.get("reason", "")).strip())
        self.assertIn(state_doc.get("windowingIntake"), ("open", "closed"))
        self.assertEqual(policy_source.read_windowing_intake(), state_doc["windowingIntake"])
        src = _make_policy(SCHED_25_FIRST)
        if state_doc["windowingIntake"] == "closed":
            with self.assertRaisesRegex(policy_source.WindowedIncomplete, "R:window-pending"):
                policy_source.validate(src)
        else:
            policy_source.validate(src)

    def test_open_intake_accepts_legal_schedules_and_refuses_illegal_pre_lean(self):
        for runs in (SCHED_152, SCHED_156, SCHED_25_FIRST, SCHED_158):
            policy_source.validate(_make_policy(runs), windowing_intake="open")
        for runs, code in ((SCHED_159, "R:window-budget"), (SCHED_256X16, "R:window-budget"), (SCHED_WIDTH8, "R:window-hardware")):
            with self.assertRaisesRegex(ValueError, code):
                policy_source.validate(_make_policy(runs), windowing_intake="open")

    def test_composable_selectors_width_checks_and_refusals(self):
        good = _make_policy(
            SCHED_25_FIRST,
            pp="shaved-pp",
            ptp="ptp21",
            shifted_add=True,
            synthesis="fallback",
            readout="coherent",
        )
        policy_source.validate(good, windowing_intake="open")
        preflight = windowed.participant_preflight(good.encode("utf-8"))
        self.assertEqual(preflight["composableDesign"]["ppProvider"], "shaved-pp")
        self.assertEqual(preflight["composableDesign"]["ptpProvider"], "ptp21")
        self.assertEqual(preflight["composableDesign"]["siteCoverage"]["U2"]["dims"], [2106, 2049])
        self.assertEqual(preflight["composableDesign"]["siteCoverage"]["U1"]["dims"], [2048, 2048, 2106])
        self.assertEqual(preflight["composableDesign"]["siteCoverage"]["U5"]["dims"], [2049, 2048, 2106])

        # Under-sized 2048-only PP/PTP claims rejected with R:window-width
        for bad in (
            _make_policy(SCHED_25_FIRST, pp="shaved-pp-2048"),
            _make_policy(SCHED_25_FIRST, pp="native-u2-2048x2048"),
            _make_policy(SCHED_25_FIRST, ptp="ptp21-2048"),
            _make_policy(SCHED_25_FIRST, ptp="native-u1u5-2048x2048x2048"),
            _make_policy(SCHED_25_FIRST, extra_lines=("def submittedPPMaxWidth : Nat := 2048",)),
            _make_policy(SCHED_25_FIRST, extra_lines=("def submittedPTPMaxWidth : Nat := 2048",)),
        ):
            with self.assertRaisesRegex(ValueError, "R:window-width"):
                policy_source.validate(bad, windowing_intake="open")

        # Unknown selector, interface swap, and bad enum values rejected with R:window-design
        for bad in (
            _make_policy(SCHED_25_FIRST, extra_lines=('def submittedUnknown : String := "x"',)),
            _make_policy(SCHED_25_FIRST, pp="ptp21"),
            _make_policy(SCHED_25_FIRST, ptp="shaved-pp"),
            _make_policy(SCHED_25_FIRST, synthesis="direct"),
            _make_policy(SCHED_25_FIRST, readout="measured"),
        ):
            with self.assertRaisesRegex(ValueError, "R:window-design"):
                policy_source.validate(bad, windowing_intake="open")

    def test_composable_pricing_distinct_totals_and_w07_controls(self):
        base_raw = _make_policy(SCHED_25_FIRST).encode("utf-8")
        base_price = wa.price_composable_windowed_design(base_raw)
        self.assertEqual(base_price["totalT"], 7_950_409_068)
        self.assertEqual(base_price["livePeakQubits"], 887_083)
        self.assertEqual(base_price["tKind"], "exact")
        self.assertEqual(base_price["unrankedSourceModelReference"]["T"], 7_949_344_108)
        self.assertIs(base_price["unrankedSourceModelReference"]["ranked"], False)

        # Verify distinct totals across representative provider/shifted-add/synthesis/readout combinations
        combos = [
            ("native-u2-2106x2049", "native-u1u5-2049x2048x2106", False, "ross_selinger", "semiclassical"),
            ("shaved-pp", "ptp21", False, "ross_selinger", "semiclassical"),
            ("shaved-pp", "ptp21", True, "ross_selinger", "semiclassical"),
            ("shaved-tree-pp", "p01-roster", True, "fallback", "semiclassical"),
            ("shaved-tree-pp", "p01-roster", True, "mixed_fallback", "coherent"),
        ]
        seen_t = set()
        for pp, ptp, sa, syn, ro in combos:
            raw = _make_policy(SCHED_25_FIRST, pp=pp, ptp=ptp, shifted_add=sa, synthesis=syn, readout=ro).encode("utf-8")
            p = wa.price_composable_windowed_design(raw)
            self.assertNotIn(p["totalT"], seen_t)
            seen_t.add(p["totalT"])
            self.assertEqual(p["exactT"] + p["exactTdg"], p["totalT"])
            self.assertEqual(p["tKind"], "exact" if syn == "ross_selinger" else "expected")

        # Shifted-add saving for (shaved-pp, ptp21) on 157 windows == 157 * (8184 + 14976 + 8184) = 4,921,008
        off_p = wa.price_composable_windowed_design(
            _make_policy(SCHED_25_FIRST, pp="shaved-pp", ptp="ptp21", shifted_add=False).encode("utf-8")
        )
        on_p = wa.price_composable_windowed_design(
            _make_policy(SCHED_25_FIRST, pp="shaved-pp", ptp="ptp21", shifted_add=True).encode("utf-8")
        )
        self.assertEqual(off_p["totalT"] - on_p["totalT"], 4_921_008)
        self.assertEqual(on_p["shiftedAddSavingT"], 4_921_008)

        # W07 negative controls: dirty host, dead selector, width underflow
        req = windowed.application_request(base_raw, None, "0" * 40, "0" * 40, "0" * 64)
        design = windowed.composable_design(base_raw)["design"]
        with self.assertRaisesRegex(ValueError, "W07:dirty-host"):
            wa.build_composable_resolver(req, design, dirty_host=True)
        with self.assertRaisesRegex(ValueError, "W07:dead-selector"):
            wa.build_composable_resolver(req, design, extra_dead_provider=True)
        with self.assertRaisesRegex(ValueError, "W07:width-underflow"):
            wa.build_composable_resolver(req, design, override_pp_max_width=2048)
        with self.assertRaisesRegex(ValueError, "W07:width-underflow"):
            wa.build_composable_resolver(req, design, override_ptp_max_width=2048)

    def test_signed_staging_result_and_tamper_refusal(self):
        src = _make_policy(
            SCHED_25_FIRST,
            pp="shaved-pp",
            ptp="p01-roster",
            shifted_add=True,
            synthesis="mixed_fallback",
            readout="semiclassical",
        )
        key = b"forshor-staging-unit-test-hmac-key-01"
        base = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()
        blob = subprocess.check_output(
            ["git", "hash-object", "-w", "--stdin"], cwd=ROOT, input=src.encode("utf-8")
        ).decode("ascii").strip()
        with tempfile.TemporaryDirectory() as tmp:
            tdir = Path(tmp)
            idx = tdir / "tmp.index"
            env = dict(os.environ, GIT_INDEX_FILE=str(idx))
            subprocess.check_call(["git", "read-tree", base], cwd=ROOT, env=env)
            subprocess.check_call(
                ["git", "update-index", "--add", "--cacheinfo", "100644", blob, "TableGeneration/Submission/Policy.lean"],
                cwd=ROOT, env=env,
            )
            tree = subprocess.check_output(["git", "write-tree"], cwd=ROOT, env=env, text=True).strip()
            head = subprocess.check_output(
                ["git", "-c", "user.name=QA", "-c", "user.email=qa@forshor.invalid",
                 "commit-tree", tree, "-p", base, "-m", "staging-composable"],
                cwd=ROOT, text=True,
            ).strip()
            key_file = tdir / "verifier.key"
            key_file.write_bytes(key)
            signed = wa.emit_windowed_submission_result(ROOT, head, key_file, tdir / "out")
            self.assertEqual(signed["schema"], wa.WINDOWED_SUBMISSION_RESULT_SCHEMA)
            self.assertEqual(signed["authenticatedScore"]["status"], "authenticated-score")
            self.assertIs(signed["authenticatedScore"]["recoveryVerified"], True)
            self.assertEqual(signed["pricingBreakdown"]["shiftedAddSavingT"], 13_161_624)
            ver = wa.verify_windowed_submission_result(signed, key)
            self.assertTrue(ver["valid"])

            # Tampered totalT must be refused
            tampered = deepcopy(signed)
            tampered["pricingBreakdown"]["totalT"] -= 1
            with self.assertRaisesRegex(ValueError, "R:auth-seal"):
                wa.verify_windowed_submission_result(tampered, key)

    @unittest.skipUnless(importlib.util.find_spec("numpy") is not None,
                         "export_v2.phase_shard imports the pricing engine (numpy); runs where the publisher's dependencies are installed")
    def test_phase_shard_plan_handles_missing_verification_json_for_windowed_runs(self):
        with tempfile.TemporaryDirectory() as tmp:
            missing = Path(tmp) / "verification.json"
            proc = subprocess.run(
                [sys.executable, "-B", "-m", "export_v2.phase_shard", "plan", str(missing)],
                cwd=ROOT / "evaluation",
                capture_output=True,
                text=True,
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertEqual(proc.stdout.strip().splitlines()[-1], "[]")


if __name__ == "__main__":
    unittest.main()

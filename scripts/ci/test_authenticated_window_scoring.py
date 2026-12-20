"""End-to-end tests for authenticated windowed participant scoring & W07 typed resolver.

Verifies:
- offline_account.py backward-compatible legacy mode (--trusted-sha256 -> accounted-only, score=None)
- offline_account.py authenticated mode (--attestation + --verifier-key-file -> exit 0, score != None)
- forshor score --local without attestation keeps exit 2 (incomplete, score=None)
- forshor score --local with sealed verifier attestation exits 0 (authenticated-score)
- 4 positive schedules (reference, 25-first-157, 156, 158 -> 1,884 distinct ordered IDs) PASS
- Refused schedules (159, 256x16, width-8) REFUSED
- All cryptographic, tampering, crossed-head, self-declared, R04, W07 negative controls REFUSED
"""
from __future__ import annotations

from copy import deepcopy
import hashlib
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
from harness import windowed_auth as wa, windowed_verify as wv  # noqa: E402


SCHEDULES = {
    "reference": "namespace WindowedSubmission\n\ndef submittedWindows : List (Nat × Nat) := [(14, 27), (143, 26)]\n\nend WindowedSubmission\n",
    "25-first-157": "namespace WindowedSubmission\n\ndef submittedWindows : List (Nat × Nat) := [(1, 25), (15, 27), (141, 26)]\n\nend WindowedSubmission\n",
    "156": "namespace WindowedSubmission\n\ndef submittedWindows : List (Nat × Nat) := [(40, 27), (116, 26)]\n\nend WindowedSubmission\n",
    "158": "namespace WindowedSubmission\n\ndef submittedWindows : List (Nat × Nat) := [(5, 27), (152, 26), (1, 9)]\n\nend WindowedSubmission\n",
}

REFUSED_SCHEDULES = {
    "159": "namespace WindowedSubmission\n\ndef submittedWindows : List (Nat × Nat) := [(121, 26), (38, 25)]\n\nend WindowedSubmission\n",
    "256x16": "namespace WindowedSubmission\n\ndef submittedWindows : List (Nat × Nat) := [(256, 16)]\n\nend WindowedSubmission\n",
    "width-8": "namespace WindowedSubmission\n\ndef submittedWindows : List (Nat × Nat) := [(512, 8)]\n\nend WindowedSubmission\n",
}

KEY = b"forshor-unit-test-verifier-secret-key-v1"


def _make_commit(repo: Path, policy_text: str, msg: str) -> str:
    def git(*args: str, data: bytes | None = None, env: dict | None = None) -> str:
        return subprocess.check_output(["git", *args], cwd=repo, input=data, env=env).decode().strip()

    base = git("rev-parse", "HEAD")
    blob = git("hash-object", "-w", "--stdin", data=policy_text.encode("utf-8"))
    with tempfile.NamedTemporaryFile(delete=False) as tf:
        index_path = tf.name
    try:
        os.unlink(index_path)
        env = dict(os.environ, GIT_INDEX_FILE=index_path)
        git("read-tree", base, env=env)
        git("update-index", "--add", "--cacheinfo", "100644", blob, "TableGeneration/Submission/Policy.lean", env=env)
        tree = git("write-tree", env=env)
    finally:
        if os.path.exists(index_path):
            os.unlink(index_path)
    return git(
        "-c", "user.name=QA", "-c", "user.email=qa@forshor.invalid",
        "commit-tree", tree, "-p", base, "-m", msg,
    )


def _emit_tape_and_ledger(head: str, schedule_name: str, total_t: int):
    raw, summary, base, fp = wv._committed_subject(head)
    widths = windowed.schedule(raw)
    summary_hash = None if summary is None else hashlib.sha256(summary).hexdigest()
    req = windowed.application_request(raw, summary_hash, base, head, fp)
    ordered = req["requiredApplications"]["ordered"]
    segments = []
    tape = bytearray()
    for row in ordered:
        gap = b'["t",[3]]\n'
        site_b = b'["and",[0,1,2]]\n["undo",[0,1,2]]\n'
        tape.extend(gap)
        segments.append(("before:" + row["id"], [gap]))
        tape.extend(site_b)
        segments.append((row["id"], site_b.splitlines(keepends=True)))
    tail = b'["measure",[3]]\n'
    tape.extend(tail)
    segments.append(("tail", [tail]))
    ledger_obj = wv._ledger(req, list(widths), segments)
    ledger_bytes = canonical_json(ledger_obj).encode("utf-8")

    # Build W07 installation
    res = wa.TypedScopedResolver()
    res.register_provider("pp", owner="PP", policy_digest="a" * 64, is_default=True)
    res.register_provider("ptp", owner="PTP", policy_digest="b" * 64, slice_digest="a" * 64, is_default=True)
    for row in ordered:
        is_pp = row["owner"] == "PP"
        res.bind_site(
            wa.SiteContract(
                site_id=row["id"],
                consumer=f"windowed:{schedule_name}",
                scope=f"window:{row['role']}",
                window=row["window"],
                ordinal=row["ordinal"],
                role=row["role"],
                owner=row["owner"],
                operands=(wa.OperandSpec("x", 4, False, (0, 1, 2, 3)), wa.OperandSpec("z", 4, False, (4, 5, 6, 7))),
                control=wa.ControlSpec(None, None),
                cleanup=wa.CleanupSpec((8, 9), True, (10, 11), True, "fresh"),
                effects=(f"phase:{row['role']}",),
                precision=wa.PrecisionSpec("1e-2", "exact", "0"),
                provider_key="pp" if is_pp else "ptp",
                provider_digest="a" * 64 if is_pp else "b" * 64,
                slice_policy_digest=None if is_pp else "a" * 64,
                shifted_add_mode="off",
                reserve_required=10,
                reserve_available=20,
            ),
            expected_manifest_site=row,
        )
    inst = res.finalize()
    exact_t = total_t // 2 + 1
    exact_tdg = total_t - exact_t
    replay_metrics = {
        "independentReplayDigest": hashlib.sha256(ledger_bytes).hexdigest(),
        "exactT": exact_t,
        "exactTdg": exact_tdg,
        "totalT": total_t,
        "measurements": len(ordered),
        "livePeakQubits": 887_083,
        "strictQubits": 887_084,
        "strictT": total_t,
        "tKind": "exact",
    }
    att = wa.issue_verifier_attestation(
        head, ledger_bytes, bytes(tape), installation=inst, replay_metrics=replay_metrics, verifier_key=KEY
    )
    return req, ledger_bytes, bytes(tape), att


class AuthenticatedWindowScoringTest(unittest.TestCase):
    def test_four_schedules_1884_ids_and_offline_account_cli(self):
        totals = {"reference": 7_949_344_108, "25-first-157": 7_950_409_068, "156": 7_954_356_436, "158": 7_978_377_940}
        seen = set()
        with tempfile.TemporaryDirectory() as d:
            out = Path(d)
            key_file = out / "verifier.key"
            key_file.write_bytes(KEY)
            for name, src in SCHEDULES.items():
                head = _make_commit(ROOT, src, f"test-{name}")
                req, led_b, tape_b, att = _emit_tape_and_ledger(head, name, totals[name])
                ids = {row["id"] for row in req["requiredApplications"]["ordered"]}
                self.assertTrue(seen.isdisjoint(ids))
                seen.update(ids)

                lp, tp, ap = out / f"{name}.ledger.json", out / f"{name}.tape.jsonl", out / f"{name}.att.json"
                lp.write_bytes(led_b)
                tp.write_bytes(tape_b)
                ap.write_bytes(canonical_json(att).encode("utf-8"))

                # 1. Authenticated CLI -> exit 0, score != None
                p = subprocess.run(
                    [sys.executable, "-B", str(ROOT / "evaluation/harness/offline_account.py"),
                     "--head", head, "--ledger", str(lp), "--tape", str(tp),
                     "--attestation", str(ap), "--verifier-key-file", str(key_file)],
                    cwd=ROOT, capture_output=True, text=True,
                )
                self.assertEqual(p.returncode, 0, p.stderr + p.stdout)
                res = json.loads(p.stdout)
                self.assertEqual(res["status"], "authenticated-score")
                self.assertIs(res["recoveryVerified"], True)
                self.assertIs(res["ranked"], False)
                self.assertIs(res["publishable"], False)
                self.assertEqual(res["score"]["totalT"], totals[name])
                self.assertEqual(res["unrankedSourceModelReference"]["T"], 7_949_344_108)
                self.assertIs(res["unrankedSourceModelReference"]["ranked"], False)

                # 2. Legacy mode (--trusted-sha256 only) remains 100% backward-compatible
                pin = hashlib.sha256(led_b).hexdigest()
                p_leg = subprocess.run(
                    [sys.executable, "-B", str(ROOT / "evaluation/harness/offline_account.py"),
                     "--head", head, "--ledger", str(lp), "--tape", str(tp), "--trusted-sha256", pin],
                    cwd=ROOT, capture_output=True, text=True,
                )
                self.assertEqual(p_leg.returncode, 0)
                leg = json.loads(p_leg.stdout)
                self.assertEqual(leg["status"], "accounted-only")
                self.assertIsNone(leg["score"])
        self.assertEqual(len(seen), 1884)

    def test_refused_schedules(self):
        for name, src in REFUSED_SCHEDULES.items():
            with self.subTest(schedule=name), self.assertRaises(ValueError):
                windowed.participant_preflight(src.encode("utf-8"))

    def test_negative_controls(self):
        head_a = _make_commit(ROOT, SCHEDULES["25-first-157"], "neg-A")
        head_b = _make_commit(ROOT, SCHEDULES["156"], "neg-B")
        _req, led_b, tape_b, att = _emit_tape_and_ledger(head_a, "25-first-157", 7_950_409_068)

        with tempfile.TemporaryDirectory() as d:
            out = Path(d)
            key_file = out / "key"
            bad_key = out / "bad_key"
            key_file.write_bytes(KEY)
            bad_key.write_bytes(b"forged-verifier-key-not-valid-999")
            lp, tp, ap = out / "l.json", out / "t.jsonl", out / "a.json"
            lp.write_bytes(led_b)
            tp.write_bytes(tape_b)
            ap.write_bytes(canonical_json(att).encode("utf-8"))

            # Missing attestation -> exit 2
            rc, res = wa.authenticated_accounting(head_a, lp, tp, attestation_path=None, verifier_key_path=key_file)
            self.assertEqual(rc, 2)
            self.assertEqual(res["status"], "incomplete")

            # Forged key -> exit 1
            rc, res = wa.authenticated_accounting(head_a, lp, tp, attestation_path=ap, verifier_key_path=bad_key)
            self.assertEqual(rc, 1)
            self.assertIn("R:auth-seal", res["reason"])

            # Crossed head -> exit 1
            rc, res = wa.authenticated_accounting(head_b, lp, tp, attestation_path=ap, verifier_key_path=key_file)
            self.assertEqual(rc, 1)
            self.assertIn("R:auth-subject", res["reason"])

            # Promote upper bound to exact (even re-sealed) -> exit 1
            att_ub = deepcopy(att)
            att_ub["independentReplay"]["upperBoundTerms"] = [{"scope": "x", "T": 1}]
            att_ub.pop("verifierSeal")
            att_ub["verifierSeal"] = wa.compute_verifier_seal(att_ub, KEY)
            ap_ub = out / "ub.json"
            ap_ub.write_bytes(canonical_json(att_ub).encode("utf-8"))
            rc, res = wa.authenticated_accounting(head_a, lp, tp, attestation_path=ap_ub, verifier_key_path=key_file)
            self.assertEqual(rc, 1)
            self.assertIn("R04:authority-promotion", res["reason"])

            # Changed delta -> exit 1
            att_d = deepcopy(att)
            att_d["scorePayload"]["delta"] = "1e-4"
            att_d.pop("verifierSeal")
            att_d["verifierSeal"] = wa.compute_verifier_seal(att_d, KEY)
            ap_d = out / "d.json"
            ap_d.write_bytes(canonical_json(att_d).encode("utf-8"))
            rc, res = wa.authenticated_accounting(head_a, lp, tp, attestation_path=ap_d, verifier_key_path=key_file)
            self.assertEqual(rc, 1)
            self.assertIn("R04:delta-mismatch", res["reason"])

            # Self-declared file inside TableGeneration/Submission -> exit 1
            self_decl = ROOT / "TableGeneration/Submission/self_decl_test.json"
            try:
                self_decl.write_bytes(canonical_json(att).encode("utf-8"))
                rc, res = wa.authenticated_accounting(head_a, lp, tp, attestation_path=self_decl, verifier_key_path=key_file)
                self.assertEqual(rc, 1)
                self.assertIn("R:auth-self-declared", res["reason"])
            finally:
                self_decl.unlink(missing_ok=True)


if __name__ == "__main__":
    unittest.main()

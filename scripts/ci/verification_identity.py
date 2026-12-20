"""Identity and read-only reuse of trusted, archived verification receipts."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import urllib.error
import urllib.request

REPOSITORY = "zapatacomputing/forshor-submissions"
SHA = re.compile(r"[a-f0-9]{40}")
# These are the actual verification inputs. CI/deployment edits do not change
# mathematical acceptance, but contract, dependency or scoring edits do.
INPUTS = ["TableGeneration", "TableGeneration.lean", "scripts/verifier.py",
          "scripts/leaderboard.py", "scripts/ci/export_benchmark_config.py",
          "leaderboard/config.json", "lakefile.lean", "lake-manifest.json", "lean-toolchain",
          "scripts/policy_verifier.py", "scripts/trusted", "scripts/check_banded_policy.py",
          "scripts/check_ptp_policy.py", "scripts/exact_width.py", "scripts/ptp_exact_width.py",
          "scripts/memcap.py", "scripts/tree_copy.py", "scripts/PTPPolicyReport.lean", "scripts/BandedPolicyReport.lean",
          "scripts/policy_json_to_lean.py", "scripts/ptp_policy_json_to_lean.py", "scripts/ci/policy_source.py",
          "evaluation/policy-trees.json", "evaluation/intake_v2.py", "evaluation/starter/pack/harness/policy_options.py",
          "evaluation/harness", "evaluation/export_v2", "evaluation/export_v2/data/synthesis", "evaluation/engine", "evaluation/tree_route"]
# Fingerprints of INPUTS whose PUBLISHED results main still accepts: main's fingerprint -> earlier fingerprints. A result
# published under them keeps its publication (its receipt, archive record and ciVerification stamp) and is not verified
# again. A new verification is never carried: its marker must be main's own identity (publication.js `archive`), and a
# pull request whose base differs from main in INPUTS is refused before any work (submission_admission.js
# `requireCurrentBase`). It applies only while main's fingerprint is exactly the key: the next change to any input ends it.
# This file is not an input, so writing the table does not move the fingerprint it names: the key is the fingerprint of
# the change's own tree and the values the fingerprints main had since the last change it did not carry (its merge
# base first), and both are recomputed whenever the change is
# rebased (one key at a time; a change that keeps the earlier ones carried lists them again under its own key, so an
# entry is never re-keyed across an input change nobody looked at). A re-run of a failed
# verification (restart_submission.js) still compares the run's base with main on INPUTS: a failed run was never
# verified, so there is nothing to carry, and a maintainer can allow a stale base there.
CARRIED = {
    # The operational ForShor pin moves (`evaluation/policy-trees.json` `forshor.ref`, 183ae1c -> its fast-forward
    # c5c1a0f) and the windowed order-finding route is added behind its own intake. The ForShor range adds one
    # PhaseTripleProduct template obligation, `PTPPolicySubmission.grow_shift_check` (every shifted adder on the exact grow
    # ladder keeps at least three wires): it holds by construction at `.shave`, and ForShor proves it at every width for the
    # reference policy and the six policies of `Submission/Policies/Board` (`Shor.PTP.Witness.*_fit`). The theorems the shave
    # boards cite are unchanged. A result published under main's fingerprint before this change stays published;
    # a new verification, on any base, runs under the rules of this change.
    "dd61fb40d82ff94c63cf168a542fc962bd6f4a79e9ee6a8b143b0c3517f9a0aa":
        ("098ed0fa94a3e67d446090a1ef4e74e2beb04d995b0ea9323f4e5b8067bb8859",),
}


def _identity(head: str, fingerprint: str) -> dict:
    key = hashlib.sha256(f"forshor-verification/v1\n{head}\n{fingerprint}".encode()).hexdigest()
    return {"schema": "forshor-verification/v1", "key": key, "headSha": head,
            "fingerprint": fingerprint}


def identity(root: Path, head: str) -> dict:
    if not SHA.fullmatch(head):
        raise ValueError("Invalid submission commit")
    tree = subprocess.check_output(["git", "--no-replace-objects", "ls-tree", "-r", "HEAD", "--", *INPUTS], cwd=root)
    if not tree:
        raise ValueError("Verification inputs are missing")
    return _identity(head, hashlib.sha256(tree).hexdigest())


def accepted(root: Path, head: str) -> list[dict]:
    """The identities a verification of `head` may carry on this checkout: its own first, then `head` under each
    fingerprint `CARRIED` keeps for this checkout's fingerprint."""
    current = identity(root, head)
    return [current, *(_identity(head, fingerprint) for fingerprint in CARRIED.get(current["fingerprint"], ()))]


def valid_receipt(receipt: dict, expected: dict) -> bool:
    return (all(receipt.get(k) == v for k, v in expected.items())
            and re.fullmatch(r"[1-9][0-9]*", str(receipt.get("runId", ""))) is not None
            and isinstance(receipt.get("runAttempt"), int) and receipt["runAttempt"] > 0
            and isinstance(receipt.get("pullRequest"), int) and receipt["pullRequest"] > 0)


def write_identity(root: Path, head: str, out: Path) -> dict:
    """Only the marker the publisher compares with main's identity (publication.js `archive`): no network, no receipt lookup."""
    expected = identity(root, head)
    out.mkdir(parents=True, exist_ok=True)
    (out / "verification-identity.json").write_text(json.dumps(expected))
    return expected


def reuse(root: Path, head: str, out: Path) -> bool:
    write_identity(root, head, out)
    for expected in accepted(root, head):
        url = (f"https://api.github.com/repos/{REPOSITORY}/contents/"
               f"results/evaluations/{expected['key']}.json?ref=submission-results")
        request = urllib.request.Request(url, headers={"Authorization": f"Bearer {os.environ['GH_TOKEN']}",
                                                      "Accept": "application/vnd.github.raw+json"})
        try:
            with urllib.request.urlopen(request, timeout=30) as response:
                receipt = json.load(response)
        except urllib.error.HTTPError as error:
            if error.code == 404:
                continue
            raise  # API outages and rate limits must not silently become cache misses.
        if not valid_receipt(receipt, expected):
            raise ValueError("Invalid trusted verification receipt")
        index_request = urllib.request.Request(
            f"https://api.github.com/repos/{REPOSITORY}/contents/leaderboard/results.json?ref=submission-results",
            headers=dict(request.header_items()))
        with urllib.request.urlopen(index_request, timeout=30) as response:
            index = json.load(response)
        policy = next((p for p in index['policies'] if p['policy_id'] == head), None)
        if not policy or policy['source'].get('run_id') != receipt['runId']:
            return False
        (out / "reused-verification.json").write_text(json.dumps(receipt))
        return True
    return False


if __name__ == "__main__":
    if sys.argv[1:] == ["--inputs"]:          # the restart workflow compares a run's base with main on exactly these paths: one list, not a copy
        print(json.dumps(INPUTS))
        raise SystemExit(0)
    parser = argparse.ArgumentParser()
    parser.add_argument("--head", required=True)
    parser.add_argument("--root", type=Path, default=Path.cwd())
    parser.add_argument("--reuse", type=Path)
    parser.add_argument("--write-identity", type=Path, metavar="DIR", help="write DIR/verification-identity.json and nothing else (no network)")
    parser.add_argument("--accepted", action="store_true", help="print the identities a verification of --head may carry, this checkout's first")
    args = parser.parse_args()
    if args.accepted:
        print(json.dumps(accepted(args.root, args.head)))
    elif args.write_identity:
        write_identity(args.root, args.head, args.write_identity)
    elif args.reuse:
        reused = reuse(args.root, args.head, args.reuse)
        print(f"reused={'true' if reused else 'false'}")
    else:
        print(json.dumps(identity(args.root, args.head)))

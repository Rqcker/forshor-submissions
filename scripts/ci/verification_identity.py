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
          "scripts/policy_verifier.py", "scripts/rust_verifier.py", "scripts/trusted", "scripts/check_banded_policy.py",
          "scripts/check_ptp_policy.py", "scripts/exact_width.py", "scripts/ptp_exact_width.py",
          "scripts/memcap.py", "scripts/tree_copy.py", "scripts/PTPPolicyReport.lean", "scripts/BandedPolicyReport.lean",
          "scripts/policy_json_to_lean.py", "scripts/ptp_policy_json_to_lean.py", "scripts/ci/policy_source.py",
          "evaluation/policy-trees.json", "evaluation/intake_v2.py", "evaluation/starter/pack/harness/policy_options.py",
          "evaluation/harness", "evaluation/export_v2", "evaluation/export_v2/data/synthesis", "evaluation/engine", "evaluation/tree_route", "evaluation/rust_v2"]
# The rest of the ForShor-Rust verify path: files a verification reads that decide which binary runs, which catalogue row
# it sees, or how its record is read back, but that are not verification RULES (a change here must not refuse every open
# pull request as stale at admission, as an INPUTS change does). They have their own fingerprint, recorded beside the
# identity (`verification-path.json`) and checked by the publisher (publication.js `archive`): a ForShor-Rust verification
# whose verify path differs from main's is verified again under main's rules before anything is archived.
VERIFY_PATH = ["evaluation/summary_tex.py", "evaluation/archive_policy.py", "evaluation/publish.py", "evaluation/publish_v2.py",
               "scripts/ci/rust_environment.py", "scripts/ci/pp_entry.py", "scripts/ci/intake-state.json",
               ".github/actions/forshor-rust-environment", ".github/workflows/table-generation-submission.yml"]
# Fingerprints of INPUTS whose PUBLISHED results main still accepts: main's fingerprint -> earlier fingerprints. A result
# published under them keeps its publication (its receipt, archive record and ciVerification stamp) and is not verified
# again. A new verification is never carried: its marker must be main's own identity (publication.js `archive`; a ForShor-Rust
# verification that is not is verified again under main's rules there instead of being refused), and a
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
    # ForShor-Rust intake rulings (Rejected verdicts, priced-only results, no A^2 Z, archive after the publisher
    # preflight, compose designs on the Order Finding board, compose names its PhaseProduct entry, ForShor-Rust
    # v1.0.1 pin, adaptive_b3 refused as a leaf by name): stricter refusals only, no change to any published
    # score. Keeps the launch carries (098ed0fa, 01d74b1e) and main's fingerprint at 9c41fb98 (84eb85de), so a
    # verification archived under it (one whose publication was refused before the epoch migration) is found again
    # and published by the maintainer's recovery, and adds main's fingerprint at e41cfee (d30e6141, this change's
    # merge base; no published row declares an adaptive_b3 leaf), and main's fingerprint at d576705 (dc6b7675, this
    # change's merge base): order-finding designs priced at the board's sizes strictly below the delta / 2 budget, new
    # results only (a published row is never re-verified, and a carried receipt is re-priced by the publish step), and
    # main's fingerprint at def420a (730afc7d, this change's merge base): the quotient_stream multiplier and its
    # quotient-* profiles refused up front as quotient_stream_unavailable (no published row selects one), and main's
    # fingerprint at the quotient_stream refusal (cb4f400a): ForShor-Rust v1.0.2 as the epoch's compatible verifier
    # (every published row reprices identically, parity report pinned) and quotient_stream offered again under it, priced
    # by the verified lowering (no published row selects one), and main's fingerprint at 074c5fe (82f69883, this change's
    # merge base): the adaptive-b3 primitive on the product boards, empty catalytic cutoffs, compose modules off the
    # default tables, non-board operand widths, merged taps and ancilla-free products on the composed wire format refused
    # up front, an AF rotation leaf priced at delta's tolerance, and a composed run's derived pool priced the same way by
    # the verification and its cold re-verify (new results only; a carried receipt is re-priced by the publish step, and
    # no published row is re-verified), and main's fingerprint at 0586cb5 (676356e4, this change's merge base): the
    # split_step_compare multiplier and its split-* profiles refused up front as split_step_compare_not_offered (priced
    # outside ForShor-Rust's refinement check; no published row selects one), and main's fingerprint at 0700d3e (ed0afe54,
    # this change's merge base): ancilla-free composed order-finding designs offered with the options whose census ForShor-Rust
    # prices and printed with it (composeSpec.ancillaFree), the rest refused up front (new results only; no published row is
    # ancilla-free and composed, and no published row is re-verified), and main's fingerprint at cf8fc1e (34b50add, this
    # change's merge base): the quotient_stream multiplier offered beside overflow "shave" on the composed wire format, held to
    # the same ancilla-free census (new results only; no published row is ancilla-free on quotient_stream, and no published
    # row is re-verified), and main's fingerprint at d69d6e3 (cd84cb08, this change's merge base): a composed design whose
    # fanned-out deltas do not all fit the budget published at 1e-2 alone, as the leaf route does (the verification's
    # 1e-2 price is unchanged, and no published row is re-verified), and main's fingerprint at 8ed8a52 (10dc5e95, this change's
    # merge base): a composed design's plain product request priced without its default module's leaf options (leaf_method,
    # max_error, max_leaf_bits, rest), which the order-finding run prices (new results only; no published row is
    # re-verified), and main's fingerprint at 588d934 (73aa0420, this change's merge base): a maintenance test reads main's
    # seeded Submission/policy.json on a submission pull request's merge commit (no verification or price changes), and
    # main's fingerprint at 7ccb897 (4be38588, this change's merge base; unchanged since 4dfcc86): a published row
    # stamped with the accepted release that re-priced it, one board delta rule shared by the intake and the exporter, leaf
    # and scanned-width panels as the results contract spells them, a non-preset declared delta refused by name, the
    # PhaseProduct entry handed to the binary on every route, and a ForShor-Rust verification under an earlier fingerprint
    # verified again by the publish step (new results only; a published row is re-verified only by that step or an
    # operator re-price, under main's rules), and main's fingerprint at aec6fb6 (1a50075c, this change's merge base): the
    # catalytic-b2 primitive and the uniform leaf on the ancilla-free PhaseTripleProduct walk published at the kick price
    # the intake sealed, each full-board preset published at the selectors the intake sealed it with, and catalytic-b2
    # beside the HRS-PP-hybrid published from its per-slot bill (new results only; no published row is re-verified), and
    # main's fingerprint at 4f7ac31 (724e029e, this change's merge base): ForShor-Rust v1.0.3 as the epoch's compatible
    # verifier under the amended compatible-release rule (every published row prices identically except the rows its
    # parity report lists, which are re-priced or retired in the release operation; a carried receipt is re-priced by
    # the publish step, and a published row is re-verified only by that step or an operator re-price, under main's
    # rules), and main's fingerprint at a368012 (2abe7fef, this change's merge base): ForShor-Rust v1.1.0 (every Q and T
    # priced from one circuit) moves the board by a re-pricing epoch migration; verifications made under main's inputs
    # stay valid until then.
    "1d6d51e289714897ec640b72c7009f940d48c044e2e8f719b51e99b8eda4f48a": (
        "098ed0fa94a3e67d446090a1ef4e74e2beb04d995b0ea9323f4e5b8067bb8859",
        "01d74b1e80519e2ce10c5b13ca101257f84c33c5332ad7481ff8c2fadaa95ced",
        "84eb85dea44af8f1ecf5d7653cf4c1222f6682a556582956f2b2d3fc888132b4",
        "d30e614131d55ef89175a062ed91663ba40f85016a919dbab20b1361be9389a3",
        "dc6b7675e59407607c8e322816cb1a642ecdd7531121908b4bd01e74036f3ccb",
        "730afc7decedd4b2e4ec97b6b99a7f18aec7f2b73ff843a63e75adb1ad56f855",
        "cb4f400a50642fc2156a88ca8cd0d70e631e29e6c550d13a0879ffbc32592a95",
        "82f69883e05b217f030ed78253edea0d8ac176e07e58138b7d315143e9be42ef",
        "676356e4b94b058e7b89d369ccf384d6240785381a8ed2b88e3ca2ed10da596a",
        "ed0afe54e528e9ac2f61014505ce35234ea97993589f3f707ed95017fde0b548",
        "34b50add9d2e0ca7b89d0723d889622545f38e5f14ca1114b41067d4291b000c",
        "cd84cb0806468075297ebff676706fddc7789a2212555fe153a1e0fcd60db0b3",
        "10dc5e95344a1400188d283ba2ce8f661108549421039cdd7072fcb98afdf8f2",
        "73aa042054f25c9a687b492f6456c129bdfce7c0a3005a6e25b5e9356202cc93",
        "4be38588ce421877e8de64ef5b5a719f46e06a55939f3f229fc9854490dd52d6",
        "1a50075ceba3a316d0cf2e75ba35c283ebdaf8fae96cc4f2c110fbbce4a52b20",
        "724e029e92260720b594ac8e2b4aa953182c3f6154d172b1c0699b1c89104106",
        "2abe7fefcd0e71a5870bee63a1123edea17bb3e31791813818d1616498ed6866",
    ),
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


def path_identity(root: Path, head: str) -> dict:
    """The verify-path fingerprint (`VERIFY_PATH`) of this checkout for `head`."""
    if not SHA.fullmatch(head):
        raise ValueError("Invalid submission commit")
    tree = subprocess.check_output(["git", "--no-replace-objects", "ls-tree", "-r", "HEAD", "--", *VERIFY_PATH], cwd=root)
    if not tree:
        raise ValueError("Verify-path files are missing")
    return {"schema": "forshor-verify-path/v1", "headSha": head, "fingerprint": hashlib.sha256(tree).hexdigest()}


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
    try:
        # Best effort: without it the publisher verifies a ForShor-Rust submission again under main's rules (the safe side).
        (out / "verification-path.json").write_text(json.dumps(path_identity(root, head)))
    except (ValueError, subprocess.CalledProcessError):
        pass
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
    parser.add_argument("--verify-path", action="store_true", help="print this checkout's verify-path fingerprint for --head")
    args = parser.parse_args()
    if args.accepted:
        print(json.dumps(accepted(args.root, args.head)))
    elif args.verify_path:
        print(json.dumps(path_identity(args.root, args.head)))
    elif args.write_identity:
        write_identity(args.root, args.head, args.write_identity)
    elif args.reuse:
        reused = reuse(args.root, args.head, args.reuse)
        print(f"reused={'true' if reused else 'false'}")
    else:
        print(json.dumps(identity(args.root, args.head)))

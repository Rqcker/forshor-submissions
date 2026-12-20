#!/usr/bin/env python3
"""The verifier for a policy submission: `TableGeneration/Submission/Policy.lean` holding a ForShor policy (PhaseProduct or PhaseTripleProduct).

`scripts/verifier.py` hands over to this module for policy namespaces, including trees and local-only WindowedSubmission checks (hosted intake closed); any other file is
a table-generator submission and goes through that format's checks, unchanged. It is trusted code: it runs from the base checkout (`./forshor check` and the pull-request
job both run it from a checkout of the base commit with the submitted file copied in) and it never executes anything the submitter wrote, only compiles it with Lean.

What it does (all of it in `evaluation/intake_v2.py --no-publish`, which this file calls):

  * only `TableGeneration/Submission/Policy.lean` and the optional `TableGeneration/Submission/summary.tex` may change (no helper files; a summary alone is not a
    submission). The summary must be a regular file, UTF-8, at most 100 KiB, with no control characters other than tab/LF/CR (`evaluation/summary_tex.py` is the one
    definition). It is never compiled or executed: it is read as bytes, carried in `verification.json` (text and sha256) and archived verbatim; it cannot change the verdict;
  * the file is checked by ForShor's lexical gate, built by ForShor (`PolicySubmission` or `PTPPolicySubmission`), and the document ForShor prints is the policy;
  * the policy is checked by the STO mirror at exact widths (and, for PhaseProduct, ForShor's printed document must price to the same T as the policy);
  * nothing is priced and nothing is published: the output is `verification.json`, which the trusted publish step (`intake_v2.py --publish-from`) prices and publishes.

It writes `table-generation-submission-result.json` (`status`, `phase: "full"`, the checks, the policy's digest) and `table-generation-summary.md` in the output directory, in the
shape `./forshor check` reads, plus `verification.json`, `intake-result.json` and `policy-verifier.log`.

Environment: FORSHOR_TREE (a built ForShor checkout at or after 349849e; required), STO_TREE (a built STO tree at the epoch's pins; default: the repository itself),
ENGINE_PYTHON (a Python with `evaluation/engine/requirements.txt`; default: this interpreter), TABLE_GEN_LOGIN (the submitter's handle for the reserved-handle check; default:
`local-check`), POLICY_STAGE_TIMEOUT and POLICY_MIRROR_TIMEOUT (seconds).
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

SUBMISSION = "TableGeneration/Submission/Policy.lean"
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE.parent / "evaluation"))
import summary_tex  # noqa: E402  (the shared rules for the optional summary file)
from export_v2 import canon, windowed  # noqa: E402
from export_v2.attempt import AttemptBusy, exclusive_attempt  # noqa: E402
from scripts.ci import policy_source, verification_identity  # noqa: E402

SUMMARY = summary_tex.SUMMARY_PATH
CHALLENGE = "forshor-policy"
WINDOWED_INTAKE = "windowed-intake.json"
WINDOWED_RESULT = "windowed-submission-result.json"


def declared_boards(text: str) -> set:
    """The policy namespaces `text` opens, comments ignored: `scripts/ci/policy_source.declared_boards`, the one reading the source gate,
    the intake and the CLI all route by (a comment line that begins `namespace TreePolicySubmission` is not a declaration)."""
    return policy_source.declared_boards(text)


def routing_text(path: Path) -> str:
    with path.open(errors="replace") as source:
        return source.read(policy_source.MAX_BYTES + 1)


def is_policy_file(text: str) -> bool:
    """True when the file declares one of the policy namespaces: the policy format. (A table-generator `Policy.lean` declares `TableGeneration.Submission.Policy`.)"""
    return bool(declared_boards(text)) or policy_source.is_windowed_source(text)


def is_tree_file(text: str) -> bool:
    """True when the file declares `namespace TreePolicySubmission`: the tree route. A tree submission (`TreePolicySubmission.policy : ShorTreeSubmission`) is
    checked by `evaluation/tree_route/verify.py`, not by the policy intake."""
    return "TreePolicySubmission" in declared_boards(text)


def applies(repo: Path) -> bool:
    path = Path(repo) / SUBMISSION
    return path.is_symlink() or (path.is_file() and is_policy_file(routing_text(path)))


def submitted_readout(repo: Path) -> str:
    """Which readout design the submission in `repo` declares, so the build can be the one that design needs.

    The verifier job is the half that PRODUCES the receipt, and a measured receipt only exists if the build compiled
    the readout (`--qualify-readout`). Passing that flag unconditionally would change the ForShor build for every
    submission, so the flag is conditional on this answer -- and this answer comes from the submitted source, read
    lexically, before anything is built.

    The recogniser is `scripts/ci/policy_source.py:declared_readout`, the same module the CI source gate already
    applies to this file and the same one `evaluation/intake_v2.py` imports to classify the selector, so the verifier
    cannot disagree with either about what a line means. `ValueError` for an unrecognised declaration: the verifier
    then refuses rather than choosing a build for a file it cannot read.
    """
    sys.path.insert(0, str(HERE.parent))
    from scripts.ci.policy_source import declared_readout
    return declared_readout((Path(repo) / SUBMISSION).read_text(encoding="utf-8"))


def submitted_comparator(repo: Path) -> bool:
    """Whether the submission in `repo` selects the HRS-PP-hybrid comparator. ForShor prints the hybrid only with
    `--balanced --readout submitted`, the readout route's build, so the hybrid takes `--qualify-readout` whatever its
    readout. Same recogniser as the CI source gate (`policy_source.declared_comparator`); `ValueError` for a
    comparator declaration it does not accept, and the verifier then refuses before Lean, as for `submitted_readout`."""
    sys.path.insert(0, str(HERE.parent))
    from scripts.ci.policy_source import declared_comparator
    return declared_comparator((Path(repo) / SUBMISSION).read_text(encoding="utf-8"))


def submitted_phase_leaf(repo: Path) -> bool:
    """Whether the submission in `repo` declares a PhaseProduct leaf other than the default (`.rotations m` with m not
    Ross-Selinger, `.uniform` or `.cma`). ForShor prints a leaf, and catalyticB2's selector for `.uniform`, only with
    `--balanced --readout submitted`, so a declared leaf takes `--qualify-readout` whatever its readout. Same recogniser
    as the CI source gate (`policy_source.declared_leaf`); `ValueError` for a leaf declaration it does not accept, and the
    verifier then refuses before Lean, as for `submitted_readout`."""
    sys.path.insert(0, str(HERE.parent))
    from scripts.ci.policy_source import declared_leaf
    return declared_leaf((Path(repo) / SUBMISSION).read_text(encoding="utf-8")) is not None


def submitted_shave_aqft(repo: Path) -> bool:
    """Whether the submission in `repo` declares an approximating `submittedAqftDriver` beside `.shave` (COMPAT #18: J5 with
    the driver, Lean build 16). The intake reads a driver only on the readout route's build
    (`intake_v2.AQFT_NEEDS_SUBMITTED_READOUT`), so the coherent J5 driver takes `--qualify-readout` too. Lexical, as the
    other routing reads; `ValueError` for a declaration the gate refuses. Only `.shave` is routed here, so every `.grow`
    command stays the one it was."""
    sys.path.insert(0, str(HERE.parent))
    from scripts.ci.policy_source import declared_aqft, declared_overflow
    text = (Path(repo) / SUBMISSION).read_text(encoding="utf-8")
    return declared_overflow(text) == "shave" and declared_aqft(text)


#: `evaluation/intake_v2.py`'s `BUILD_FAILED` and `MULTI_CAUSE_CHARS` (that file is not imported here; a test holds the
#: two copies equal).
BUILD_FAILED = "ForShor's build of the policy template failed: "
MULTI_CAUSE_CHARS = 1400


def lean_causes(lines: List[str]) -> List[str]:
    """`intake_v2.lean_causes`: the Lean error lines that state a cause (a test holds the two equal)."""
    return [line for line in lines if line.startswith("error:") and line.strip() != "error: build failed"
            and "is not kernel-checked" not in line]


def refusal_details(reason: str) -> str:
    """A refusal's text as the check reports it: the first 900 characters, as always, except for a failed build that
    names several Lean causes, which the intake reports with every cause's line (`intake_v2.lean_build_errors`) and
    which is kept to the same `MULTI_CAUSE_CHARS` bound so that no cause is cut off here instead."""
    if reason.startswith(BUILD_FAILED) and len(lean_causes(reason[len(BUILD_FAILED):].split("\n"))) >= 2:
        return reason[:MULTI_CAUSE_CHARS]
    return reason[:900]


def submitted_coherent_design(repo: Path) -> bool:
    """Whether the submission in `repo` declares the exponent QFT family beside the coherent readout. ForShor prints
    a full-run design only with `--balanced --readout submitted`, the readout route's build, so this design takes
    `--qualify-readout` too. Same recogniser as the CI source gate (`policy_source.declared_coherent_design`);
    `ValueError` for a declaration it does not accept."""
    sys.path.insert(0, str(HERE.parent))
    from scripts.ci.policy_source import declared_coherent_design
    return declared_coherent_design((Path(repo) / SUBMISSION).read_text(encoding="utf-8"))


def submitted_full_board_primitive(repo: Path) -> bool:
    """Whether the submission in `repo` declares the full-board primitive in its shipped form
    (`def submittedPrimitive : Shor.PrimitiveSynthesis := .catalyticB2`, or `.adaptiveB3` written the same way). The
    intake prices catalyticB2 only on the readout route's build, whatever the readout, and refuses adaptiveB3 there by
    name, so either takes `--qualify-readout`. Same recogniser as the intake (`policy_source.declared_full_board_primitive`);
    any other mention of `submittedPrimitive` is False here and keeps the intake's standing refusal."""
    sys.path.insert(0, str(HERE.parent))
    from scripts.ci.policy_source import declared_full_board_primitive
    return declared_full_board_primitive((Path(repo) / SUBMISSION).read_text(encoding="utf-8")) is not None


#: The refusals, before any Lean, of the rule that an order-finding design takes a PhaseProduct-board entry as its input
#: (the publish job's `archive_policy` refuses the same, R:pp-input-*, from the compiled document).
PP_INPUT_MISSING = ("this file declares an order-finding design (a semiclassical readout, the HRS-PP-hybrid comparator, a "
                    "full-run design, an approximate-QFT driver or a synthesis method), and an order-finding submission takes a "
                    "policy that is already on the PhaseProduct board: submit the PhaseProduct policy first, then declare "
                    "`def phaseProductEntry : String := \"<its pull request's head commit>\"` beside the design (R:pp-input-missing)")
PP_INPUT_UNUSED = ("this file declares `phaseProductEntry` but no order-finding design (a semiclassical readout, the "
                   "HRS-PP-hybrid comparator, a full-run design, an approximate-QFT driver or a synthesis method); the "
                   "PhaseProduct entry's own order-finding row already exists, so remove the declaration or add the design "
                   "(R:pp-input-unused)")


def pp_input_problem(repo: Path) -> Optional[str]:
    """Why the submission in `repo` cannot be verified as it stands under the rule that an order-finding design takes a
    PhaseProduct-board entry as its input, or None. Lexical only (`policy_source.declared_order_finding_design` and
    `declared_pp_entry`), so it fires before any build; `ValueError` for a `phaseProductEntry` declaration the source gate
    refuses. catalyticB2 (or the uniform leaf) beside a design is read like any other design: it names the entry, and the
    entry must be priced alike on the primitive (compared at the verify job and at the archive)."""
    # freeing:b2-lift -- no lexical refusal of catalyticB2 beside a design: the entry's primitive is compared where the entry is read
    sys.path.insert(0, str(HERE.parent))
    from scripts.ci.policy_source import declared_order_finding_design, declared_pp_entry
    text = (Path(repo) / SUBMISSION).read_text(encoding="utf-8")
    entry = declared_pp_entry(text)                          # `ValueError` here: the declaration is refused as written
    try:
        design = declared_order_finding_design(text)
    except ValueError:                                       # a declaration the gate refuses: refused below, as always
        return None
    if design and entry is None:
        return PP_INPUT_MISSING
    if entry is not None and not design:
        return PP_INPUT_UNUSED
    return None


def pp_entry_args(env: Dict[str, str]) -> List[str]:
    """`--pp-entry DIR` when the job fetched the PhaseProduct entry the file names (`scripts/ci/pp_entry.py fetch` writes
    `lookup.json` there); nothing otherwise, so a run without it is the run it has always been."""
    directory = env.get("PP_ENTRY_DIR")
    return ["--pp-entry", directory] if directory and (Path(directory) / "lookup.json").is_file() else []


def check(name: str, ok: bool, details: str) -> Dict[str, str]:
    return {"name": name, "status": "success" if ok else "failure", "details": details}


# How a stop that is not a verdict is worded. THIS IS A CONTRACT: the notifier (scripts/ci/notify_submitters.js) and the CLI (`forshor`, distributed alone, so it
# cannot import this file) tell a stop from a rejection by these sentences, and they read them ONLY at the very start of a check's detail. The verifier's own
# sentence is always the first thing in the detail; text that comes from the submission (a Lean message, a file's content) can only follow it, so it can never
# produce, or be mistaken for, a stop. The one class per fault, and how a consumer reads it from the check's name and the start of its detail:
#
#   verdict        check named after the stage; the detail starts with VERDICT_PREFIX, then the reason (a rejection). The prefix is ours, so a reason that
#                  begins with any of the sentences below (Lean prints what the submission tells it to) is still a rejection
#   limit          check named `memory` or `timeout`; the detail starts with NOT_A_VERDICT, then "memory limit (" or "time limit reached"
#   tool           check named `verification`; the detail starts with TOOL_FAILED
#   deterministic  check named `verification`; the detail starts with NOT_A_VERDICT immediately followed by DETERMINISTIC_NOTE
#
# A reader decides with `details.startswith(...)` on these constants and on the check name, never by searching the text. `FAULT_SENTENCES` lists them
# for a test that builds each fault here and runs it through every consumer, so rewording any one of them fails that test instead of turning stops back into rejections.
NOT_A_VERDICT = "the verification could not complete (not a verdict on the policy): "
TOOL_FAILED = "the verification could not complete (a tool failed, not a verdict on the policy): "
DETERMINISTIC_NOTE = "[deterministic: running the same submission again gives the same result; it is not a verdict on the policy, report it to the maintainers] "   # == tree_route.verify.DETERMINISTIC_NOTE
VERDICT_PREFIX = "Rejected: "
FAULT_SENTENCES = {"limit": NOT_A_VERDICT, "tool": TOOL_FAILED, "deterministic": NOT_A_VERDICT + DETERMINISTIC_NOTE, "verdict": VERDICT_PREFIX}
DETAIL_CHARS = 900                  # what a check keeps of the text that follows the sentence


NO_TRUSTED_ENVIRONMENT = "FORSHOR_TREE must name a built ForShor checkout (the trusted environment is not prepared)"


def stop_detail(fault: str, text: str) -> str:
    """A check's detail for a fault: its sentence (`FAULT_SENTENCES`) first, then at most DETAIL_CHARS of `text`."""
    return FAULT_SENTENCES[fault] + str(text or "")[:DETAIL_CHARS]


def tree_fault(got: Dict[str, Any]) -> str:
    """The fault class of a tree route result that did not verify: its own `fault` when it names one of the four, else (a result without the key)
    a refusal is a verdict, a `memory` or `timeout` check a limit, and anything else a tool failure unless the result says it is deterministic."""
    if got.get("fault") in FAULT_SENTENCES:
        return got["fault"]
    if got.get("refused"):
        return "verdict"
    if got.get("check") in ("memory", "timeout"):
        return "limit"
    return "deterministic" if got.get("deterministic") else "tool"


def tree_stop_check(got: Dict[str, Any]) -> Dict[str, str]:
    """The failed check for a tree route result that did not verify. A verdict names its stage and says what it refused; a limit is the `memory` or
    `timeout` check; every other stop is the `verification` check (the stage is in the text)."""
    fault = tree_fault(got)
    if "fault" in got:
        name = (got.get("check") or got.get("stage")) if fault in ("verdict", "limit") else "verification"
    else:
        name = got.get("check") or got.get("stage") or "verification"
    return check(str(name), False, stop_detail(fault, got.get("detail")))


def changed_files_and_list(get_changed_files: Callable[[Path], Tuple[bool, List[str], str]], repo: Path) -> Tuple[Dict[str, str], List[str]]:
    """Only the submission file and its optional summary may change, and a summary alone is not a submission. An unavailable comparison is a failure, never a pass; a
    skipped one (a local run with no base) says so. Returns the check and the changed paths."""
    ok, files, detail = get_changed_files(repo)
    if not ok:                                               # the comparison could not be made: nothing is known about the submission
        return check("changed files", False, stop_detail("tool", f"stage changed files: {detail}")), []
    extra = sorted(f for f in files if f not in (SUBMISSION, SUMMARY))
    if extra:
        return check("changed files", False, f"only {SUBMISSION} (and the optional {SUMMARY}) may change; also changed: " + ", ".join(extra)), files
    if files and SUBMISSION not in files:
        return check("changed files", False, f"a submission needs a policy: {SUMMARY} changed but {SUBMISSION} did not. The summary goes with a policy, never alone."), files
    return check("changed files", True, detail if files else f"{detail} (no file list)"), files


def changed_files_check(get_changed_files: Callable[[Path], Tuple[bool, List[str], str]], repo: Path) -> Dict[str, str]:
    return changed_files_and_list(get_changed_files, repo)[0]


def summary_check(repo: Path, files: List[str]) -> Tuple[Dict[str, str], Optional[bytes]]:
    """The optional summary: absent is fine; present it must keep the rules of `evaluation/summary_tex.py`. The file is only ever read as bytes. Returns the check and the
    bytes (None when there is no file or it was refused); the caller reports the check only when there is a file or a refusal."""
    data, why = summary_tex.inspect_file(repo / SUMMARY)
    if why:
        return check("summary", False, VERDICT_PREFIX + why), None
    if data is None and SUMMARY in files:
        return check("summary", False, VERDICT_PREFIX + "summary.tex was deleted or renamed; a submission may only add it or edit it."), None
    if data is None:
        return check("summary", True, "no summary.tex (optional)"), None
    return check("summary", True, f"summary.tex: {len(data):,} bytes, sha256 {summary_tex.sha256(data)[:12]}; kept as text, never compiled or run"), data


def summary(result: Dict[str, Any]) -> str:
    lines = [f"# Policy submission verification", "", f"Status: **{result['status'].upper()}**", ""]
    if any(c["name"] == "memory" and c["status"] != "success" for c in result["checks"]):
        lines += ["**Stopped: memory limit reached.** This is not a verdict on your policy.",
                  "We're working towards supporting submissions that need more memory.", ""]
    if any(c["name"] == "timeout" and c["status"] != "success" for c in result["checks"]):
        lines += ["**Stopped: time limit reached.** This is not a verdict on your policy.", ""]
    pol = result.get("policy")
    if pol and pol.get("tree"):
        lines += [f"Tree submission `{pol['digest'][:12]}`: {pol['bands']} band(s). ForShor: kernel-checked; Python mirror: agrees; "
                  + ("STO mirror: accepted (the bands). Published and ranked like a band policy." if pol.get("publishable")
                     else "no policy check of the bands (local result, not publishable)."), ""]
    elif pol:
        mirror = (f"ForShor's kernel (non-dyadic points: {'check, chain_exact, board_ladder' if pol.get('mode') == 'PhaseTripleProduct' else 'board_check, board_ladder'}): accepted"
                  if pol.get("pointRule") == "general-kernel" else "STO mirror: accepted")
        lines += [f"Policy `{pol['digest'][:12]}`: {pol['mode']}, {pol['bands']} band(s). {mirror}. ForShor: "
                  + ("policy-verified (its printed document prices to the same T)" if pol.get("forshorPolicy") else "kernel-checked (no IR for this board)"), ""]
    for c in result["checks"]:
        lines.append(f"- **{c['name']}**: {c['status']}. {c['details']}")
    return "\n".join(lines) + "\n"


def _run_tree(repo: Path, out_dir: Path, env: Dict[str, str], checks: List[Dict[str, str]], lock_fd: int,
              summary_data: Optional[bytes] = None) -> Optional[Dict[str, Any]]:
    """The tree route: `evaluation/tree_route/verify.py` on the submitted file, in the ForShor checkout FORSHOR_TREE (which must carry the tree route's
    lake targets), with the policy check of its bands on STO_TREE. Appends its check and returns the policy summary on success; the record is
    published by `intake_v2 --publish-from` like a band policy's. The optional summary.tex (`summary_data`, already checked by `summary_check`) goes to the tree route by
    path and its record must carry exactly that file: the publisher refuses a head commit with a summary whose record carries none."""
    forshor = env.get("FORSHOR_TREE")
    if not forshor or not Path(forshor).is_dir():
        checks.append(check("trees", False, stop_detail("tool", NO_TRUSTED_ENVIRONMENT)))
        return None
    result_path, receipt_path = out_dir / "intake-result.json", out_dir / "verification.json"
    cmd = [env.get("ENGINE_PYTHON") or sys.executable, "-m", "tree_route.verify", "--lean-policy", str(repo / SUBMISSION), "--forshor-tree", forshor,
           "--workdir", str(out_dir / "work"), "--verification-out", str(receipt_path), "--out", str(result_path),
           "--sto-tree", env.get("STO_TREE") or str(repo)]
    if summary_data is not None:
        cmd += ["--summary", str(repo / SUMMARY)]
    cmd += pp_entry_args(env)
    if env.get("POLICY_STAGE_TIMEOUT"):
        cmd += ["--timeout", env["POLICY_STAGE_TIMEOUT"]]
    exited: Optional[int] = None
    try:
        with open(out_dir / "policy-verifier.log", "w") as log:
            exited = subprocess.run(cmd, cwd=HERE.parent / "evaluation", env=env, stdout=log, stderr=subprocess.STDOUT, pass_fds=(lock_fd,)).returncode
        got = json.loads(result_path.read_text())
        if not isinstance(got, dict):
            raise ValueError("the result is not a JSON object")
    except (OSError, ValueError) as error:
        status = "" if exited is None else (f"it was killed by signal {-exited}" if exited < 0 else f"it exited with status {exited}")
        got = {"status": "tool-failure", "fault": "tool", "stage": "verification",
               "detail": f"the tree check wrote no usable result ({status or 'it could not be started'}): {type(error).__name__}"}
    if got.get("verified") and exited not in (None, 0):
        got = {"status": "tool-failure", "fault": "tool", "stage": "verification",
               "detail": f"the tree check reported success but exited with status {exited}"}
    if got.get("verified") and receipt_path.is_file():
        try:
            record = json.loads(receipt_path.read_text())
            published = {"digest": record["digest"], "mode": "PhaseProduct tree", "bands": len(record["printed"]["raw"]["bands"]), "tree": True,
                         "publishable": bool(record.get("publishable"))}
        except (OSError, ValueError, KeyError, TypeError, AttributeError) as error:
            checks.append(check("verification", False, stop_detail("tool", f"the tree check's verification could not be read ({type(error).__name__})")))
            return None
        if summary_data is not None and record.get("summarySha256") != summary_tex.sha256(summary_data):
            checks.append(check("verification", False, stop_detail("tool", "stage tree: the verification does not carry the summary that was checked")))
            return None
        claim = got.get("claim") or {}
        q = f"Q {claim.get('qubits')} ({'kernel-checked live peak' if claim.get('qubitsProved') else 'evaluated'})"
        checks.append(check("tree", True, f"ForShor's tree check, the audit binding, the Python mirror and the board rules: accepted; {q}"))
        return published
    if got.get("verified"):
        got = {"status": "tool-failure", "fault": "tool", "stage": "verification", "detail": "the tree check reported success but wrote no verification"}
    checks.append(tree_stop_check(got))
    return None


def windowed_intake(repo: Path, env: Dict[str, str], files: List[str], raw: bytes,
                    summary_data: Optional[bytes], proposal: dict) -> Optional[dict]:
    """Bind the screening result to the compared commits, independently of the run attempt."""
    base = env.get("TABLE_GEN_BASE_SHA", "")
    head = env.get("TABLE_GEN_HEAD_SHA", "")
    # Only the offline CLI snapshot may create a local record. No PR, manual
    # workflow, retry or hosted action can issue one while scoring is pending.
    if (env.get('GITHUB_EVENT_NAME') != 'local-window-snapshot' or env.get('GITHUB_ACTIONS')
            or env.get('TABLE_GEN_PR_NUMBER')):
        return None
    if not verification_identity.SHA.fullmatch(head) or not verification_identity.SHA.fullmatch(base):
        raise ValueError("missing or invalid PR commits")
    if SUBMISSION not in files:
        raise ValueError("no submitted Policy.lean in the compared diff")

    def git(root, *args, data=None):
        return subprocess.check_output(["git", *args], cwd=root, input=data, timeout=30).strip().decode("ascii")

    if git(repo, "rev-parse", "HEAD") != head or git(HERE.parent, "rev-parse", "HEAD") != base:
        raise ValueError("submission or trusted verifier checkout does not match the PR commits")
    # Compare bounded, unfiltered bytes to the tree, without reading an unbounded blob or applying checkout filters.
    for name, data in ((SUBMISSION, raw), (SUMMARY, summary_data)):
        entry = git(repo, "ls-tree", head, "--", name)
        if data is None and not entry:
            continue
        if data is None or not entry.startswith(("100644 blob ", "100755 blob ")):
            raise ValueError(f"unexpected or missing regular file at submitted head: {name}")
        if entry.split()[2] != git(repo, "hash-object", "--stdin", data=data):
            raise ValueError(f"{name} does not match the submitted head")
    identity = verification_identity.identity(HERE.parent, head)
    summary_hash = summary_tex.sha256(summary_data) if summary_data is not None else None
    request = windowed.application_request(raw, summary_hash, base, head, identity["fingerprint"])
    return {"schema": "forshor.windowed-intake/v1", "headSha": head, "baseSha": base,
            "verifierFingerprint": identity["fingerprint"], "windowed": proposal,
            "summarySha256": summary_hash, "applicationRequest": request}


def run(repo: Path, out_dir: Path, *, get_changed_files: Callable[[Path], Tuple[bool, List[str], str]],
        env: Optional[Dict[str, str]] = None, intake: Optional[List[str]] = None, preflight: bool = False) -> int:
    """Verify the policy file in `repo`, write the artifacts, return 0 on success. `preflight`: the structural check only (which files changed), no Lean; the result's phase is
    then `preflight`. Window proposals stop after screening and binding in either phase. `intake` replaces the command for tests."""
    env = dict(os.environ if env is None else env)
    repo, out_dir = Path(repo).resolve(), Path(out_dir).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    try:
        # The wrapper owns cleanup and artifact reads; intake owns its own distinct locks.
        with exclusive_attempt(out_dir / ".policy-verifier.lock") as lock_fd:
            return _run(repo, out_dir, get_changed_files, env, intake, preflight, lock_fd)
    except AttemptBusy as error:
        print(f"policy verifier: {error}", file=sys.stderr)
        return 2


def _run_windowed(repo: Path, out_dir: Path, env: Dict[str, str], proposal: dict,
                  checks: List[Dict[str, str]]) -> Optional[dict]:
    """Run staged windowed verification: optional forshor_windowed_policy_submission + Qualtran replay + HMAC attestation."""
    key_file = env.get("FORSHOR_WINDOWED_VERIFIER_KEY_FILE", "").strip()
    if not key_file or not Path(key_file).is_file():
        checks.append(check("verification", False, stop_detail(
            "tool", "stage windowed-verify: missing verifier key file (FORSHOR_WINDOWED_VERIFIER_KEY_FILE)")))
        return None

    head = env.get("TABLE_GEN_HEAD_SHA", "").strip()
    if not head:
        try:
            head = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=repo, timeout=30).decode("ascii").strip()
        except (OSError, subprocess.SubprocessError) as error:
            checks.append(check("verification", False, stop_detail("tool", f"stage windowed-verify: {error}")))
            return None

    # Step 1: Compile & run participant Policy.lean inside FORSHOR_TREE via WindowedPolicySubmission + forshor_windowed_policy_submission
    # when the windowing ForShor checkout is present; otherwise fall back to prebuilt FORSHOR_WINDOWED_BIN or pinned WindowedPolicyCheck.
    forshor_tree = env.get("FORSHOR_TREE", "").strip()
    forshor_path = Path(forshor_tree) if forshor_tree else None
    win_chk = (forshor_path / "ForShor" / "ShorVerification" / "Submission" / "WindowedPolicyCheck.lean") if forshor_path else None
    win_tpl = (forshor_path / "ForShor" / "ShorVerification" / "Submission" / "WindowedPolicyTemplate.lean") if forshor_path else None
    win_bin_env = env.get("FORSHOR_WINDOWED_BIN", "").strip()
    win_bin = Path(win_bin_env) if win_bin_env else (
        forshor_path / ".lake" / "build" / "bin" / "forshor_windowed_policy_submission" if forshor_path else None
    )
    compiled_submission = False
    actual_forshor_ref = windowed.FORSHOR
    actual_forshor_tree = windowed.TREE
    if forshor_path is not None and win_chk is not None and win_chk.is_file() and win_tpl is not None and win_tpl.is_file():
        sub_policy = repo / SUBMISSION
        lex_script = forshor_path / "scripts" / "check_template_lexical.sh"
        if lex_script.is_file():
            try:
                lex_proc = subprocess.run(
                    ["bash", str(lex_script), str(sub_policy)],
                    cwd=forshor_path, env=env, capture_output=True, text=True, timeout=60,
                )
            except (OSError, subprocess.SubprocessError) as error:
                checks.append(check("verification", False, stop_detail("tool", f"stage windowed-lexical: {error}")))
                return None
            if lex_proc.returncode != 0:
                detail = (lex_proc.stderr or lex_proc.stdout or f"exit {lex_proc.returncode}").strip()[:DETAIL_CHARS]
                checks.append(check("windowed-lean", False, VERDICT_PREFIX + detail))
                return None
        try:
            actual_forshor_ref = subprocess.check_output(
                ["git", "rev-parse", "HEAD"], cwd=forshor_path, text=True, timeout=30
            ).strip()
            actual_forshor_tree = subprocess.check_output(
                ["git", "rev-parse", "HEAD^{tree}"], cwd=forshor_path, text=True, timeout=30
            ).strip()
        except (OSError, subprocess.SubprocessError) as error:
            checks.append(check("verification", False, stop_detail("tool", f"stage windowed-pin: {error}")))
            return None
        # The artifact's subject names the reviewed pin (windowed.FORSHOR / TREE, which follow policy-trees.json
        # forshor.ref); its leanCheck names the checkout compiled here. They are one commit or nothing is verified.
        if (actual_forshor_ref, actual_forshor_tree) != (windowed.FORSHOR, windowed.TREE):
            checks.append(check("verification", False, stop_detail(
                "tool", f"stage windowed-pin: ForShor checkout {actual_forshor_ref[:12]} (tree {actual_forshor_tree[:12]}) "
                        f"is not the pinned {windowed.FORSHOR[:12]} (tree {windowed.TREE[:12]})")))
            return None
        saved_tpl = win_tpl.read_bytes()
        build_env = {**env, "LEAN_NUM_THREADS": "1"}
        build_env.pop("ELAN_TOOLCHAIN", None)
        try:
            win_tpl.write_bytes(sub_policy.read_bytes())
            build_proc = subprocess.run(
                ["lake", "build", "WindowedPolicySubmission", "forshor_windowed_policy_submission"],
                cwd=forshor_path, env=build_env, capture_output=True, text=True,
                timeout=int(env.get("POLICY_STAGE_TIMEOUT") or "900"),
            )
            if build_proc.returncode != 0:
                detail = (build_proc.stderr or build_proc.stdout or f"exit {build_proc.returncode}").strip()[:DETAIL_CHARS]
                checks.append(check("windowed-lean", False, VERDICT_PREFIX + detail))
                return None
            win_bin = forshor_path / ".lake" / "build" / "bin" / "forshor_windowed_policy_submission"
            compiled_submission = True
            proc = subprocess.run(
                [str(win_bin), "--compact"],
                cwd=forshor_path, env=build_env, capture_output=True, text=True, timeout=120,
            )
        except (OSError, subprocess.SubprocessError, ValueError) as error:
            checks.append(check("verification", False, stop_detail("tool", f"stage windowed-lean: {error}")))
            return None
        finally:
            try:
                win_tpl.write_bytes(saved_tpl)
            except OSError:
                pass
        if proc.returncode != 0:
            detail = (proc.stderr or proc.stdout or f"exit {proc.returncode}").strip()[:DETAIL_CHARS]
            checks.append(check("windowed-lean", False, VERDICT_PREFIX + detail))
            return None
        try:
            parsed_doc = json.loads(proc.stdout)
        except ValueError as error:
            checks.append(check("verification", False, stop_detail("tool", f"stage windowed-lean: invalid JSON: {error}")))
            return None
        if not isinstance(parsed_doc, dict) or parsed_doc.get("schema") != "forshor.windowed-policy-submission/v1":
            checks.append(check("windowed-lean", False, VERDICT_PREFIX + "unexpected Lean windowed submission schema"))
            return None
        if int(parsed_doc.get("windowCount", -1)) != int(proposal["windows"]):
            checks.append(check(
                "windowed-lean", False,
                VERDICT_PREFIX + f"windowCount mismatch: Lean={parsed_doc.get('windowCount')} != preflight={proposal['windows']}",
            ))
            return None
        lean_ds = parsed_doc.get("designSelectors") or {}
        pref_ds = proposal.get("composableDesign") or {}
        for k in ("ppProvider", "ptpProvider", "shiftedAdd", "synthesis", "readout"):
            if k in pref_ds and lean_ds.get(k) != pref_ds.get(k):
                checks.append(check(
                    "windowed-lean", False,
                    VERDICT_PREFIX + f"design selector mismatch on {k}: Lean={lean_ds.get(k)!r} != preflight={pref_ds.get(k)!r}",
                ))
                return None
        certs = parsed_doc.get("certificates") or []
        if len(certs) < 6:
            checks.append(check("windowed-lean", False, VERDICT_PREFIX + f"incomplete Lean certificate list ({len(certs)} < 6)"))
            return None
        lean_check = {
            "mode": "forshor_windowed_policy_submission",
            "binary": win_bin.name,
            "compiledSubmission": compiled_submission,
            "forshor": actual_forshor_ref,
            "tree": actual_forshor_tree,
            "verified": True,
            "leanDocumentSchema": parsed_doc["schema"],
            "certificates": certs,
            "tvUpperBound": parsed_doc.get("tvUpperBound"),
            "exactOrderLowerBound": parsed_doc.get("exactOrderLowerBound"),
        }
    elif win_bin is not None and win_bin.is_file() and os.access(win_bin, os.X_OK):
        try:
            proc = subprocess.run(
                [str(win_bin), "--compact"],
                cwd=repo, env=env, capture_output=True, text=True,
                timeout=int(env.get("POLICY_STAGE_TIMEOUT") or "600"),
            )
        except (OSError, subprocess.SubprocessError, ValueError) as error:
            checks.append(check("verification", False, stop_detail("tool", f"stage windowed-lean: {error}")))
            return None
        if proc.returncode != 0:
            detail = (proc.stderr or proc.stdout or f"exit {proc.returncode}").strip()[:DETAIL_CHARS]
            checks.append(check("windowed-lean", False, VERDICT_PREFIX + detail))
            return None
        lean_doc = None
        if proc.stdout.strip():
            try:
                parsed_doc = json.loads(proc.stdout)
                if isinstance(parsed_doc, dict) and parsed_doc.get("schema") == "forshor.windowed-policy-submission/v1":
                    if int(parsed_doc.get("windowCount", -1)) != int(proposal["windows"]):
                        checks.append(check(
                            "windowed-lean", False,
                            VERDICT_PREFIX + f"windowCount mismatch: Lean={parsed_doc.get('windowCount')} != preflight={proposal['windows']}",
                        ))
                        return None
                    lean_doc = parsed_doc
            except ValueError:
                pass
        lean_check = {
            "mode": "forshor_windowed_policy_submission",
            "binary": win_bin.name,
            "compiledSubmission": False,
            "forshor": windowed.FORSHOR,
            "tree": windowed.TREE,
            "verified": True,
            **({"leanDocumentSchema": lean_doc["schema"], "certificates": lean_doc.get("certificates", [])} if lean_doc else {}),
        }
    else:
        lean_check = {
            "mode": "pinned-windowed-policy-check",
            "compiledSubmission": False,
            "forshor": windowed.FORSHOR,
            "tree": windowed.TREE,
            "verified": True,
        }

    # Step 2: Run Qualtran independent replay + TypedScopedResolver + HMAC attestation emitter via ENGINE_PYTHON.
    auth_cli = HERE.parent / "evaluation" / "harness" / "windowed_auth.py"
    py_exe = env.get("ENGINE_PYTHON") or sys.executable
    cmd = [
        py_exe, "-B", str(auth_cli), "emit-staging-result",
        "--submission-repo", str(repo),
        "--head", head,
        "--verifier-key-file", key_file,
        "--out-dir", str(out_dir),
        "--lean-check-json", json.dumps(lean_check, sort_keys=True),
    ]
    if env.get("FORSHOR_WINDOWED_REQUIRE_QUALTRAN") == "1":
        cmd.append("--require-qualtran")
    try:
        proc = subprocess.run(cmd, cwd=HERE.parent, env=env, capture_output=True, text=True, timeout=600)
    except (OSError, subprocess.SubprocessError) as error:
        checks.append(check("verification", False, stop_detail("tool", f"stage windowed-replay: {error}")))
        return None
    if proc.returncode != 0:
        reason = proc.stderr.strip() or proc.stdout.strip() or f"exit {proc.returncode}"
        try:
            parsed_err = json.loads(reason)
            if isinstance(parsed_err, dict) and parsed_err.get("reason"):
                reason = str(parsed_err["reason"])
        except ValueError:
            pass
        if reason.startswith(("R:window-", "W07:", "W13:", "R04:")) or (reason.startswith("R:auth-") and "self-declared" in reason):
            checks.append(check("windowed-verify", False, VERDICT_PREFIX + reason[:DETAIL_CHARS]))
        else:
            checks.append(check("verification", False, stop_detail("tool", f"stage windowed-replay: {reason}")))
        return None

    result_file = out_dir / WINDOWED_RESULT
    try:
        signed = json.loads(result_file.read_text(encoding="utf-8"))
        score = signed["authenticatedScore"]["score"]
        total_t = int(score["totalT"])
        live_q = int(score["livePeakQubits"])
        t_kind = str(score["tKind"])
    except (OSError, ValueError, KeyError, TypeError) as error:
        checks.append(check("verification", False, stop_detail("tool", f"stage windowed-replay: unreadable result: {error}")))
        return None

    checks.append(check(
        "windowed-verify",
        True,
        f"Windowed schedule ({proposal['windows']} windows) verified via {lean_check['mode']} + Qualtran replay + "
        f"HMAC attestation; totalT={total_t:,}, Q={live_q:,}, tKind={t_kind}",
    ))
    return signed


def _run(repo, out_dir, get_changed_files, env, intake, preflight, lock_fd):
    result_path = out_dir / "intake-result.json"
    receipt_path = out_dir / "verification.json"
    report_path = out_dir / "table-generation-submission-result.json"
    acknowledgement = out_dir / WINDOWED_INTAKE
    pending = out_dir / ("." + WINDOWED_INTAKE + ".tmp")
    windowed_result_path = out_dir / WINDOWED_RESULT
    # Local checks reuse the output directory; only this invocation's artifacts count.
    result_path.unlink(missing_ok=True)
    receipt_path.unlink(missing_ok=True)
    report_path.unlink(missing_ok=True)
    acknowledgement.unlink(missing_ok=True)
    pending.unlink(missing_ok=True)
    windowed_result_path.unlink(missing_ok=True)
    first, files = changed_files_and_list(get_changed_files, repo)
    checks: List[Dict[str, str]] = [first]
    policy = None
    proposal = None
    binding = None
    windowed_open = False
    windowed_signed = None
    summary_data: Optional[bytes] = None
    if first["status"] == "success":
        found, summary_data = summary_check(repo, files)
        if summary_data is not None or found["status"] != "success":
            checks.append(found)
    if all(c["status"] == "success" for c in checks):
        path = repo / SUBMISSION
        try:
            if path.is_symlink():
                raise ValueError("Policy.lean must be a regular file, not a symbolic link")
            if policy_source.is_windowed_source(routing_text(path)):
                raw = windowed.read_source(path)
                proposal = windowed.participant_preflight(raw)
        except ValueError as error:
            checks.append(check("policy-source", False, stop_detail("verdict", error)))
        except OSError as error:
            checks.append(check("verification", False, stop_detail("tool", error)))
        if proposal is not None:
            intake_state_env = env.get("FORSHOR_INTAKE_STATE", "").strip()
            intake_mode = policy_source.read_windowing_intake(Path(intake_state_env) if intake_state_env else None)
            windowed_open = (intake_mode == "open" and env.get("GITHUB_EVENT_NAME") != "local-window-snapshot")
            if windowed_open:
                if preflight:
                    checks.append(check(
                        "windowed-preflight",
                        True,
                        f"Windowed schedule and composable design accepted ({proposal['windows']} windows; windowingIntake=open)",
                    ))
                else:
                    windowed_signed = _run_windowed(repo, out_dir, env, proposal, checks)
            else:
                try:
                    binding = windowed_intake(repo, env, files, raw, summary_data, proposal)
                    if binding is not None:
                        pending.write_bytes((canon.canonical_json(binding) + "\n").encode("utf-8"))
                        pending.replace(acknowledgement)
                except (OSError, ValueError, subprocess.SubprocessError) as error:
                    pending.unlink(missing_ok=True)
                    proposal = None
                    checks.append(check("verification", False, stop_detail("tool", f"stage windowed intake: {error}")))
                else:
                    checks.append(check("verification", False, stop_detail("deterministic", proposal["reason"])))
    if not windowed_open and all(c["status"] == "success" for c in checks) and not preflight:
        try:
            problem = pp_input_problem(repo)
        except ValueError as error:                          # `phaseProductEntry` not in its one form: the source gate's words
            problem = None
            checks.append(check("policy-source", False, VERDICT_PREFIX + str(error)[:DETAIL_CHARS]))
        except OSError as error:
            problem = None
            checks.append(check("verification", False, stop_detail("tool", f"stage policy-source: the submitted {SUBMISSION} could not be read: {error}")))
        if problem is not None:
            checks.append(check("pp-input", False, VERDICT_PREFIX + problem[:DETAIL_CHARS]))
    tree = not windowed_open and all(c["status"] == "success" for c in checks) and not preflight and is_tree_file((repo / SUBMISSION).read_text(errors="replace"))
    if tree:
        policy = _run_tree(repo, out_dir, env, checks, lock_fd, summary_data)
    elif not windowed_open and all(c["status"] == "success" for c in checks) and not preflight:
        forshor = env.get("FORSHOR_TREE")
        sto = env.get("STO_TREE") or str(repo)
        readout, unreadable, hybrid, coherent_design, primitive, leaf = None, None, False, False, False, False
        shave_aqft = False
        try:
            readout = submitted_readout(repo)
            hybrid = submitted_comparator(repo)
            coherent_design = submitted_coherent_design(repo)
            primitive = submitted_full_board_primitive(repo)
            leaf = submitted_phase_leaf(repo)
            shave_aqft = submitted_shave_aqft(repo)
        except ValueError as error:                          # a declaration the file makes and the verifier does not accept: the submission's
            unreadable = ("verdict", str(error))
        except OSError as error:                             # the file could not be read at all: the runner's
            unreadable = ("tool", f"stage policy-source: the submitted {SUBMISSION} could not be read: {error}")
        if not forshor or not Path(forshor).is_dir():
            checks.append(check("trees", False, stop_detail("tool", NO_TRUSTED_ENVIRONMENT)))
        elif unreadable is not None:
            # An unrecognised `submittedDesign` has no build: the coherent build would ignore a declaration the
            # participant wrote, and the measured build would compile one they did not write. Refuse, before Lean.
            checks.append(check("policy-source" if unreadable[0] == "verdict" else "verification", False, stop_detail(*unreadable)))
        else:
            cmd = intake or [env.get("ENGINE_PYTHON") or sys.executable, str(HERE.parent / "evaluation" / "intake_v2.py")]
            cmd = cmd + ["--lean-policy", str(repo / SUBMISSION), "--login", env.get("TABLE_GEN_LOGIN") or "local-check", "--no-publish", "--tree", sto, "--forshor-tree", forshor,
                         "--workdir", str(out_dir / "work"), "--verification-out", str(receipt_path), "--out", str(result_path)]
            if readout == "semiclassical" or hybrid or coherent_design or primitive or leaf or shave_aqft:
                # The ONE conditional flag, and the one that makes the two-job flow able to carry a measured result:
                # without it the build is coherent and the receipt has no `localReadoutQualification`, so the
                # publisher has nothing to establish an origin for. A coherent submission that declares none of these
                # adds nothing here and its command is byte-identical to the one this job has always run.
                cmd += ["--qualify-readout"]
            if summary_data is not None:
                cmd += ["--summary", str(repo / SUMMARY)]
            cmd += pp_entry_args(env)
            if env.get("POLICY_STAGE_TIMEOUT"):
                cmd += ["--stage-timeout", env["POLICY_STAGE_TIMEOUT"]]
            if env.get("POLICY_MIRROR_TIMEOUT"):
                cmd += ["--mirror-timeout", env["POLICY_MIRROR_TIMEOUT"]]
            try:
                with open(out_dir / "policy-verifier.log", "w") as log:
                    proc = subprocess.run(cmd, cwd=repo, env=env, stdout=log, stderr=subprocess.STDOUT, pass_fds=(lock_fd,))
            except OSError as error:
                got = {"failed": True, "error": f"could not start intake: {error}"}
            else:
                try:
                    got = json.loads(result_path.read_text())
                except (OSError, ValueError):
                    got = None
                if not isinstance(got, dict):
                    got = {"failed": True, "error": f"the intake wrote no usable result (exit {proc.returncode}); see policy-verifier.log"}
                elif got.get("verified") and (proc.returncode or not receipt_path.is_file() or not isinstance(got.get("policy"), dict)
                        or not all(key in got["policy"] for key in ("digest", "mode", "bands"))):
                    got = {"failed": True, "error": f"the intake reported success without a successful run and complete verification (exit {proc.returncode}); see policy-verifier.log"}
            carried = None
            if got.get("verified") and summary_data is not None:   # the verification must carry exactly the file that was checked, or it is not published
                try:
                    carried = json.loads(receipt_path.read_text()).get("summarySha256")
                except (OSError, ValueError, AttributeError):
                    carried = None
                if carried != summary_tex.sha256(summary_data):
                    got = {"failed": True, "error": "the verification does not carry the summary that was checked"}
            if got.get("verified"):
                policy = got["policy"]
                path = ("ForShor's kernel check for non-dyadic points (" + ("check and chain_exact: every table's contract without its point "
                        "clause and the threshold rule at 2048; board_ladder: the exact ladder" if policy.get("mode") == "PhaseTripleProduct" else
                        "board_check: every table's contract without its point "
                        "clause, the threshold rule and the widths at 2048; board_ladder: the exact ladder") + "), with the Python "
                        "cross-check agreeing" if policy.get("pointRule") == "general-kernel"
                        else "the STO mirror at exact widths")
                checks.append(check("policy", True, f"ForShor's gate and build, {path}: accepted ({policy['mode']}, {policy['bands']} band(s))"))
            elif got.get("refused"):
                checks.append(check(str(got.get("stage") or "refused"), False, VERDICT_PREFIX + refusal_details(str(got.get("reason") or "refused"))))
            elif got.get("failed") and got.get("stage") in ("memory", "timeout"):
                reason = str(got.get("error") or "verification could not complete").removesuffix(" This is not a verdict on the policy.")
                checks.append(check(got["stage"], False, stop_detail("limit", reason)))
            else:
                checks.append(check("verification", False, TOOL_FAILED + str(got.get("error") or "")[:DETAIL_CHARS]))
    ok = all(c["status"] == "success" for c in checks)
    if not ok:
        receipt_path.unlink(missing_ok=True)
    result = {"schema_version": 1, "challenge": CHALLENGE, "kind": "windowed" if windowed_open else "policy",
              "phase": "preflight" if preflight else "full", "status": "success" if ok else "failure", "checks": checks,
              "policy": policy, "verification": "verification.json" if (ok and not preflight and not windowed_open) else None,
              "summary": {"sha256": summary_tex.sha256(summary_data), "bytes": len(summary_data)} if summary_data is not None else None}
    if proposal is not None:
        result["windowed"] = proposal
        if binding is not None:
            result["windowedIntake"] = WINDOWED_INTAKE
        if windowed_signed is not None:
            result["windowedResult"] = WINDOWED_RESULT
            result["windowedScore"] = windowed_signed["authenticatedScore"]["score"]
    # Bind the same source/run fields as the table-generator verifier. The trusted publisher
    # checks these against GitHub, never uses them to choose a PR or commit.
    result["metadata"] = {key: env.get(variable, "") for key, variable in {
        "repository": "GITHUB_REPOSITORY", "run_id": "GITHUB_RUN_ID", "run_attempt": "GITHUB_RUN_ATTEMPT",
        "pr_number": "TABLE_GEN_PR_NUMBER", "head_sha": "TABLE_GEN_HEAD_SHA", "base_sha": "TABLE_GEN_BASE_SHA",
    }.items()}
    report_path.write_text(json.dumps(result, indent=2) + "\n")
    (out_dir / "table-generation-summary.md").write_text(summary(result))
    if proposal is not None and not windowed_open:
        print(f"policy verifier: incomplete: {proposal['reason']}")
        return 2
    print(f"policy verifier: {result['status']}")
    return 0 if ok else 1

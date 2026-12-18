"""Policy-level evidence, converted from harness records into the contract's `Verification`.

Rules (the publisher's validators enforce the same on the other side, so breaking one here is rejected there, not ignored):
  * evidence is for ONE policy (its digest), so a record can never vouch for another;
  * a record counts only if the harness accepted it, at exact widths, at the model's width, for the same bands, on the exact
    policy file the envelope names;
  * evidence is valid only for the toolchain it ran on, and an epoch fixes the toolchain: the Lean version, the STO base and
    the ForShor pin must equal the model's. Evidence from any other tree is reported, never silently used.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import signal
import subprocess
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from . import point_rule
from .attempt import exclusive_attempt
from .canon import policy_digest, sha256_hex

SCHEMA = "forshor.mirror-evidence/v1"
HARNESS = {"pp": "check_banded_policy", "full": "check_banded_policy", "ptp": "check_ptp_policy"}
MIRROR_CLAIM = "policy-algebra-and-exact-widths"
FORSHOR_CLAIM = "forshor-policy-submission"

Result = Tuple[Optional[Dict[str, Any]], Optional[str]]


def tree_pins(tree: Path) -> Dict[str, Optional[str]]:
    """What a Lean tree says about itself: its toolchain, its ForShor pin, and the STO commit its provenance note (`PROVENANCE.md`) says it is based on."""
    lean = (tree / "lean-toolchain").read_text().strip() if (tree / "lean-toolchain").exists() else None
    pin = None
    manifest = tree / "lake-manifest.json"
    if manifest.exists():
        for package in json.loads(manifest.read_text()).get("packages", []):
            if package.get("name") in ("Fast_multiplication", "ForShor"):
                pin = package.get("rev")
    base = None
    notes = tree / "PROVENANCE.md"
    if notes.exists():
        m = re.search(r"upstream `main` at `([0-9a-f]{7,40})`", notes.read_text())
        base = m.group(1) if m else None
    return {"lean": lean, "forshorPin": pin, "stoBase": base}


def _ran(pins: Dict[str, Optional[str]], model: Dict[str, Any]) -> Tuple[Optional[Dict[str, str]], Optional[str]]:
    sto = model["sto"]["commit"]
    if not pins.get("stoBase") or not sto.startswith(pins["stoBase"]):
        return None, f"the tree's STO base ({pins.get('stoBase')}) is not the model's ({sto[:9]})"
    if pins.get("lean") != model["lean"]:
        return None, f"ran on {pins.get('lean')}, the epoch is {model['lean']}"
    if pins.get("forshorPin") != model["forshor"]["pin"]:
        return None, f"ran with ForShor {str(pins.get('forshorPin'))[:9]}, the epoch pins {model['forshor']['pin'][:9]}"
    return {"lean": pins["lean"], "stoCommit": sto, "forshorPin": pins["forshorPin"]}, None


def _policy_hash_problem(envelope_hash: Any, record_hash: Any) -> Optional[str]:
    if not all(isinstance(h, str) and re.fullmatch(r"[0-9a-f]{64}", h) for h in (envelope_hash, record_hash)):
        return "missing or malformed policy-file SHA-256"
    if envelope_hash != record_hash:
        return "the record checked a different file than the envelope names"
    return None


def stomirror_from_envelope(envelope: Dict[str, Any], policy_json: Dict[str, Any], model: Dict[str, Any], board: str) -> Result:
    """The contract's `stoMirror` evidence for `policy_json`, or (None, why not)."""
    if envelope.get("schema") != SCHEMA:
        return None, "not a mirror-evidence envelope"
    if envelope.get("harness") in (point_rule.HARNESS, point_rule.PTP_HARNESS):
        return _general_from_envelope(envelope, policy_json, model, board)
    if envelope.get("harness") == point_rule.TREE_HARNESS:
        return _tree_general_from_envelope(envelope, policy_json, model, board)
    if envelope.get("harness") != HARNESS[board]:
        return None, f"harness {envelope.get('harness')} is not the {board} board's ({HARNESS[board]})"
    if envelope.get("policyDigest") != policy_digest(policy_json):
        return None, "the evidence is for another policy"
    rec = envelope.get("record") or {}
    if rec.get("verdict") != "accepted":
        stage = (rec.get("rejection") or {}).get("stage")
        return None, f"the harness did not accept it ({rec.get('verdict')}, stage {stage})"
    # The two harnesses name the width rule differently: check_banded_policy writes `widths_rule`, check_ptp_policy writes `widths`.
    # (Found by running both for real: the first draft read only `widths_rule` and refused a genuinely accepted PTP record.)
    rule = rec.get("widths_rule", rec.get("widths"))
    if rule != "exact" or rec.get("target_width") != model["n"]:
        return None, "the record is not an exact-width check at the model's width"
    if rec.get("mode") != policy_json["mode"] or rec.get("bands") != [{"threshold": b["threshold"], "k": b["k"]} for b in policy_json["bands"]]:
        return None, "the record's mode or bands differ from the policy's"
    file = envelope.get("policyFile")
    why = _policy_hash_problem(file.get("sha256") if isinstance(file, dict) else None, rec.get("policy_sha256"))
    if why is not None:
        return None, why
    ran, why = _ran(envelope.get("tree") or {}, model)
    if ran is None:
        return None, why
    return {"harness": envelope["harness"], "widths": "exact", "verdict": "accepted", "recordSha256": sha256_hex(rec),
            "claim": MIRROR_CLAIM, "ran": ran}, None


def _general_from_envelope(envelope: Dict[str, Any], policy_json: Dict[str, Any], model: Dict[str, Any], board: str) -> Result:
    """`stoMirror` evidence for a policy on non-dyadic points (`point_rule`, `general-kernel`): ForShor's kernel proof
    (`board_check`, `board_ladder`, at the pinned verifier) and the Python cross-check that agreed with it. The
    cross-check is re-derived here and must be the record's; a record without the kernel's fields is refused. The
    PhaseProduct and PhaseTripleProduct boards have their own harness (`point_rule.FLAVOUR`): each admits its own mode only."""
    from .readout_overlay import VERIFIER_PIN
    if board not in ("pp", "full", "ptp"):
        return None, f"the general point rule has no {board} board"
    flavour = point_rule.FLAVOUR.get(policy_json.get("mode"))
    if flavour is None or envelope.get("harness") != flavour["harness"] or (board == "ptp") != (policy_json.get("mode") == point_rule.TRIPLE):
        return None, f"the general point rule's evidence is for the other board: a {board} policy takes its own board's harness"
    if envelope.get("policyDigest") != policy_digest(policy_json):
        return None, "the evidence is for another policy"
    if point_rule.policy_rule(policy_json) != point_rule.GENERAL:
        return None, "every point of this policy is dyadic, so its evidence is the STO mirror's, not the general path's"
    rec = envelope.get("record") or {}
    if rec.get("verdict") != "accepted":
        return None, f"the general path did not accept it ({rec.get('verdict')}, stage {(rec.get('rejection') or {}).get('stage')})"
    file = envelope.get("policyFile")
    why = _policy_hash_problem(file.get("sha256") if isinstance(file, dict) else None, rec.get("policy_sha256"))
    if why is not None:
        return None, why
    if rec.get("policy_sha256") != hashlib.sha256(point_rule.policy_bytes(policy_json)).hexdigest():
        return None, "the record checked a different file than this policy's"
    why = point_rule.check_kernel_record(rec, policy_json, model["n"], VERIFIER_PIN)
    if why is not None:
        return None, why
    ran, why = _ran(envelope.get("tree") or {}, model)
    if ran is None:
        return None, why
    return {"harness": flavour["harness"], "widths": "exact", "verdict": "accepted", "recordSha256": sha256_hex(rec),
            "claim": flavour["claim"], "ran": ran, "pointRule": point_rule.GENERAL, "kernel": rec["kernel"]}, None


def _tree_general_from_envelope(envelope: Dict[str, Any], policy_json: Dict[str, Any], model: Dict[str, Any],
                                board: str) -> Result:
    """`stoMirror` evidence for a tree's palette, dyadic or not: ForShor's kernel proof (`board_tables` and the tree's
    widths, at the pinned verifier) and the Python cross-check that agreed with it, re-derived here."""
    from .readout_overlay import VERIFIER_PIN
    if board not in ("pp", "full"):
        return None, f"a tree is a PhaseProduct submission, not one for the {board} board"
    if envelope.get("policyDigest") != policy_digest(policy_json):
        return None, "the evidence is for another palette"
    rec = envelope.get("record") or {}
    file = envelope.get("policyFile")
    why = _policy_hash_problem(file.get("sha256") if isinstance(file, dict) else None, rec.get("policy_sha256"))
    if why is not None:
        return None, why
    if rec.get("policy_sha256") != hashlib.sha256(point_rule.policy_bytes(policy_json)).hexdigest():
        return None, "the record checked a different file than this palette's"
    why = point_rule.check_tree_kernel_record(rec, policy_json, VERIFIER_PIN)
    if why is not None:
        return None, why
    ran, why = _ran(envelope.get("tree") or {}, model)
    if ran is None:
        return None, why
    return {"harness": point_rule.TREE_HARNESS, "widths": "exact", "verdict": "accepted", "recordSha256": sha256_hex(rec),
            "claim": point_rule.SHAVE_TREE_CLAIM if "shaveIrSha256" in rec["kernel"] else point_rule.TREE_CLAIM,
            "ran": ran, "pointRule": point_rule.policy_rule(policy_json),
            "kernel": rec["kernel"]}, None


def tree_general_envelope(policy_json: Dict[str, Any], tree: Path, out_dir: Path, kernel: Dict[str, Any]) -> Dict[str, Any]:
    """The tree route's envelope for a palette (`harness` = `point_rule.TREE_HARNESS`), dyadic or not, from ForShor's
    kernel record (`point_rule.tree_kernel_block`). The Python cross-check runs beside it and must accept the palette,
    or `Unverified` is raised: the kernel decides."""
    tree, out_dir = Path(tree).resolve(), Path(out_dir).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    with exclusive_attempt(out_dir / ".mirror.lock"):
        digest = policy_digest(policy_json)
        policy_bytes = point_rule.policy_bytes(policy_json)
        policy_file = out_dir / f"{digest[:16]}.policy.json"
        policy_file.write_bytes(policy_bytes)
        sha = hashlib.sha256(policy_bytes).hexdigest()
        cross = point_rule.tree_cross_check(policy_json, sha)
        if cross["verdict"] != "accepted":
            raise Unverified("ForShor's kernel accepted the palette, but the Python cross-check refuses a table: "
                             + "; ".join(f"band {b['band']}: {'; '.join(b['problems'])}" for b in cross["tables"]
                                         if b["problems"]))
        record = point_rule.tree_kernel_record(policy_json, kernel, cross, sha)
        (out_dir / f"{digest[:16]}.record.json").write_text(json.dumps(record, indent=1, ensure_ascii=False))
        envelope = {"schema": SCHEMA, "policyDigest": digest, "policyFile": {"name": policy_file.name, "sha256": sha},
                    "harness": point_rule.TREE_HARNESS, "record": record, "tree": tree_pins(tree)}
        (out_dir / f"{digest[:16]}.evidence.json").write_text(json.dumps(envelope, indent=1, ensure_ascii=False))
        return envelope


def forshor_from_seed(rec: Dict[str, Any], model: Dict[str, Any]) -> Result:
    """The demo's ForShor evidence on a seed record. Its runs name the ForShor commit they ran on, so it counts only at the pin."""
    lean = rec.get("lean") or {}
    if lean.get("status") != "policy-verified" or not lean.get("policy_verified"):
        return None, lean.get("reason") or f"ForShor status is {lean.get('status')}"
    run = next((r for r in lean.get("runs", []) if r.get("status") == "lean-ok"), None)
    if run is None:
        return None, "no successful ForShor run"
    commit = (run.get("forshor") or {}).get("commit")
    if commit != model["forshor"]["pin"]:
        return None, f"verified at ForShor {str(commit)[:9]}, the epoch pins {model['forshor']['pin'][:9]}"
    return {"verified": True, "bandsAgree": bool(run.get("printed_policy_matches")), "irPriceAgrees": bool(run.get("conversion_agrees")),
            "claim": FORSHOR_CLAIM, "forshorCommit": commit}, None


def stomirror_from_seed(rec: Dict[str, Any], model: Dict[str, Any]) -> Result:
    """A seed's mirror record names a Lean toolchain and a tree hash only, not the STO and ForShor revisions the contract needs."""
    m = rec.get("sto_mirror") or {}
    if m.get("status") != "accepted":
        return None, f"mirror status is {m.get('status')}"
    if m.get("lean_toolchain") != model["lean"]:
        return None, f"ran on {m.get('lean_toolchain')}, the epoch is {model['lean']}"
    return None, "the record names a tree hash but not the STO and ForShor revisions it ran on"


class EvidenceStore:
    """Envelopes found in a directory, or only the envelope of the current attempt."""

    def __init__(self, directory: Optional[Path] = None, *, envelope: Optional[Dict[str, Any]] = None):
        self.by_digest: Dict[str, List[Dict[str, Any]]] = {}
        if isinstance(envelope, dict) and envelope.get("schema") == SCHEMA and isinstance(envelope.get("policyDigest"), str):
            self.by_digest[envelope["policyDigest"]] = [envelope]
        elif envelope is None and directory:
            for path in sorted(Path(directory).glob("*.json")):
                env = json.loads(path.read_text())
                if env.get("schema") == SCHEMA:
                    self.by_digest.setdefault(env["policyDigest"], []).append(env)

    def stomirror(self, policy_json: Dict[str, Any], model: Dict[str, Any], board: str) -> Result:
        envs = self.by_digest.get(policy_digest(policy_json), [])
        if not envs:
            return None, "no mirror evidence for this policy"
        reasons = []
        for env in envs:
            evidence, why = stomirror_from_envelope(env, policy_json, model, board)
            if evidence:
                return evidence, None
            reasons.append(why)
        return None, "; ".join(dict.fromkeys(r for r in reasons if r))


def run_mirror(policy_json: Dict[str, Any], board: str, tree: Path, out_dir: Path, *, cap_gb: float = 12.0,
               timeout: int = 7200, python: str = sys.executable, stage_timeout: Optional[int] = None,
               fast: bool = False, deadline_epoch: Optional[float] = None) -> Dict[str, Any]:
    """Run the tree's own harness on a policy and wrap the result as an envelope. The harness needs a BUILT Lean tree at the
    epoch's pins, and takes minutes. Large PhaseTripleProduct certificates can exceed 10 GB on Linux. The shared 12 GB
    replay cap applies to local checks, hosted verification and any replay during publication. The
    policy is written first and the harness hashes that very file, which is what binds the record to the policy. ``stage_timeout`` is the
    harness's own per-stage limit (its default is 3600 s; a PhaseProduct policy with an 8-way top band ran past it in the report stage).
    ``fast`` passes `--fast` to either harness: it skips the interpreted report stage (hours for an 8-way band: the interpreter never memoises
    the closures a `State` is built from, so the cost doubles every ~10 operations) and lets the kernel certificate prove the ladder (see
    `check_banded_policy.py` and the fork's `check_ptp_policy.py`). The tree must have the option: trees from before it reject the argument.

    The point rule (`point_rule`) picks the path: a PhaseProduct policy with a non-dyadic point is not the STO mirror's
    (its contract has `validPoint?`); it is kernel-checked in the submission's ForShor build, so here it gets the general
    path's refusal at `points` (`general_envelope` without a kernel record), and the intake builds its envelope from the
    kernel's proof instead. Every other policy runs the tree's harness exactly as before.

    ``deadline_epoch`` (epoch seconds) is handed to the harness as ``POLICY_JOB_DEADLINE``: none of its Lean commands then runs past it
    (the harness cuts each from it, see `scripts/memcap.py:Deadline`)."""
    tree, out_dir = Path(tree).resolve(), Path(out_dir).resolve()
    if not tree.is_dir():
        raise NotADirectoryError(tree)
    out_dir.mkdir(parents=True, exist_ok=True)
    if board in ("pp", "full", "ptp") and _general_rule(policy_json):
        return general_envelope(policy_json, tree, out_dir)
    # PTP generates source in the supplied tree; PP must not copy that tree mid-write.
    with exclusive_attempt(tree) as tree_fd, exclusive_attempt(out_dir / ".mirror.lock") as out_fd:
        return _run_mirror(policy_json, board, tree, out_dir, cap_gb, timeout, python, stage_timeout, fast, (tree_fd, out_fd), deadline_epoch)


def _general_rule(policy_json: Dict[str, Any]) -> bool:
    try:
        return point_rule.policy_rule(policy_json) == point_rule.GENERAL
    except point_rule.PointRuleError:
        return False                    # an unreadable point is the harness's to refuse, as it always was


class Unverified(RuntimeError):
    """ForShor's kernel and the Python cross-check disagree on a policy: a tool failure, never a verdict."""


def general_envelope(policy_json: Dict[str, Any], tree: Path, out_dir: Path,
                     kernel: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """The general path's envelope for a policy on non-dyadic points (PhaseProduct, or PhaseTripleProduct with its own harness
    name, `point_rule.FLAVOUR`), the same files and shape as the harness's (`harness` = `point_rule.HARNESS`). `kernel` is ForShor's kernel record (`point_rule.kernel_block`, both
    theorems built, the ladder module's sha256); the intake obtains it from the submission's ForShor build. Without it
    the record is a refusal at `points`. With it, the Python cross-check (`point_rule.check_policy`) runs beside the
    kernel's verdict and must agree with it, or `Unverified` is raised: the kernel decides, the cross-check never
    does."""
    tree, out_dir = Path(tree).resolve(), Path(out_dir).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    with exclusive_attempt(out_dir / ".mirror.lock"):
        digest = policy_digest(policy_json)
        policy_file = out_dir / f"{digest[:16]}.policy.json"
        record_file = out_dir / f"{digest[:16]}.record.json"
        evidence_file = out_dir / f"{digest[:16]}.evidence.json"
        evidence_file.unlink(missing_ok=True)
        record_file.unlink(missing_ok=True)
        policy_bytes = point_rule.policy_bytes(policy_json)
        policy_file.write_bytes(policy_bytes)
        sha = hashlib.sha256(policy_bytes).hexdigest()
        cross = point_rule.check_policy(policy_json, point_rule.BOARD_WIDTH, policy_sha256=sha)
        flavour = point_rule.FLAVOUR.get(policy_json.get("mode"), point_rule.FLAVOUR[point_rule.PAIR])
        if kernel is None:
            record = {"tool": flavour["harness"], "pointRule": point_rule.GENERAL, "policy_sha256": sha,
                      "target_width": point_rule.BOARD_WIDTH, "widths_rule": "exact", "verdict": "rejected",
                      "mode": policy_json.get("mode"), "bands": cross["bands"],
                      "rejection": {"stage": "points", "reason": "a table on non-dyadic points is admitted by ForShor's "
                                    "kernel check in the submission's build (" + ("PolicySubmission.board_check and board_ladder"
                                    if flavour is point_rule.FLAVOUR[point_rule.PAIR] else "PTPPolicySubmission.check, chain_exact "
                                    "and board_ladder") + "), and this run has none", "detail": ""}}
        elif cross["verdict"] != "accepted" or cross.get("exact_ladder") != kernel.get("exactLadder"):
            rej = cross.get("rejection") or {}
            raise Unverified("ForShor's kernel accepted the policy, but the Python cross-check "
                             + (f"refused it at {rej.get('stage')}: {rej.get('reason')}" if cross["verdict"] != "accepted"
                                else f"computes the ladder {cross.get('exact_ladder')}, not the kernel's "
                                     f"{kernel.get('exactLadder')}"))
        else:
            record = point_rule.kernel_record(policy_json, kernel, cross, sha)
        record_file.write_text(json.dumps(record, indent=1, ensure_ascii=False))
        envelope = {"schema": SCHEMA, "policyDigest": digest, "policyFile": {"name": policy_file.name, "sha256": sha},
                    "harness": flavour["harness"], "record": record, "tree": tree_pins(tree)}
        evidence_file.write_text(json.dumps(envelope, indent=1, ensure_ascii=False))
        return envelope


def _run_mirror(policy_json, board, tree, out_dir, cap_gb, timeout, python, stage_timeout, fast, lock_fds, deadline_epoch=None):
    digest = policy_digest(policy_json)
    policy_file = out_dir / f"{digest[:16]}.policy.json"
    record_file = out_dir / f"{digest[:16]}.record.json"
    evidence_file = out_dir / f"{digest[:16]}.evidence.json"
    # This invocation owns these outputs. A crash must not leave an earlier pass.
    evidence_file.unlink(missing_ok=True)
    record_file.unlink(missing_ok=True)
    policy_bytes = json.dumps(policy_json, indent=1, ensure_ascii=False).encode("utf-8")
    policy_file.write_bytes(policy_bytes)
    policy_sha256 = hashlib.sha256(policy_bytes).hexdigest()
    script = "check_ptp_policy.py" if board == "ptp" else "check_banded_policy.py"
    # The harness runs lake and `lean --run` underneath it, and when its own stage times out it leaves the interpreter running (full CPU,
    # and it blocks the next check). So it gets its own process group, and the whole group is swept when it ends, however it ends.
    # Only this group is touched: never another session's Lean.
    # Its output goes to a log file, never a pipe: an orphan inherits a pipe and would hold it open, so waiting on it would block until
    # the orphan exits.
    log_file = out_dir / f"{digest[:16]}.harness.log"
    with open(log_file, "w") as log:
        proc = subprocess.Popen([python, str(tree / "scripts" / script), str(policy_file), "--target-width", "2048", "--widths", "exact",
                                 "--cap-gb", str(cap_gb), "--out", str(record_file)] + (["--timeout", str(stage_timeout)] if stage_timeout else [])
                                + (["--fast"] if fast else []),
                                cwd=tree, stdout=log, stderr=subprocess.STDOUT,
                                env=dict(os.environ, **({"POLICY_JOB_DEADLINE": f"{deadline_epoch:.3f}"} if deadline_epoch is not None else {})),
                                start_new_session=True, pass_fds=lock_fds)
        timed_out = None
        try:
            proc.wait(timeout=timeout)
        except subprocess.TimeoutExpired as error:
            timed_out = error
        finally:
            try:
                os.killpg(proc.pid, signal.SIGKILL)   # timed out, or a leaked `lean --run` outlived the harness; an empty group is not found
            except ProcessLookupError:
                pass
            proc.wait()
    if timed_out:
        record_file.unlink(missing_ok=True)
        raise timed_out
    if not record_file.exists():
        raise RuntimeError(f"the harness wrote no record (exit {proc.returncode}): {log_file.read_text()[-400:]}")
    record = json.loads(record_file.read_text())
    if not isinstance(record, dict):
        raise RuntimeError("the harness did not write a usable record")
    if proc.returncode and record.get("verdict") == "accepted":
        record_file.unlink()
        raise RuntimeError(f"the harness returned an accepted record but exited {proc.returncode}")
    if record.get("verdict") == "accepted":
        why = ("the submitted policy file changed during the mirror attempt" if policy_file.read_bytes() != policy_bytes
               else _policy_hash_problem(policy_sha256, record.get("policy_sha256")))
        if why is not None:
            record_file.unlink()
            raise RuntimeError(why)
    envelope = {"schema": SCHEMA, "policyDigest": digest,
                 "policyFile": {"name": policy_file.name, "sha256": policy_sha256},
                "harness": HARNESS[board], "record": record, "tree": tree_pins(tree)}
    evidence_file.write_text(json.dumps(envelope, indent=1, ensure_ascii=False))
    return envelope

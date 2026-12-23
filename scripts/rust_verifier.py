#!/usr/bin/env python3
"""Trusted verifier for ForShor-Rust policy submissions (`Submission/policy.json` or `--legacy-compat` `Policy.lean`).

Enforces:
  - Exact changed-file allowlist:
      * Native mode: `{Submission/policy.json}` + optional `Submission/summary.tex`
      * `--legacy-compat` mode: `{TableGeneration/Submission/Policy.lean}` + optional `TableGeneration/Submission/summary.tex`
    No helper files, no symlinks, no summary alone, no deleted/renamed summary.
  - Exact `FAULT_SENTENCES` contract shared with `scripts/policy_verifier.py`, `scripts/ci/notify_submitters.js`,
    and `./forshor`.
  - Zero Lean/Mathlib invocation: native JSON goes straight through strict parsing + pinned `ForShor-Rust` CLI +
    Qualtran `forshor.circuit_ir/v1` cross-check; `--legacy-compat` translates canonical `Policy.lean` lexically via
    `evaluation/rust_v2/legacy_lean_bridge.py` before running the exact same Rust pipeline.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys
from typing import Any, Callable, Dict, List, Optional, Tuple

sys.dont_write_bytecode = True

HERE = Path(__file__).resolve().parent
REPO_ROOT = HERE.parent
for _p in (str(REPO_ROOT), str(REPO_ROOT / "evaluation"), str(REPO_ROOT / "evaluation" / "rust_v2")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import intake_rust  # noqa: E402
import legacy_lean_bridge  # noqa: E402
import summary_tex  # noqa: E402

RUST_SUBMISSION = "Submission/policy.json"
RUST_SUMMARY = "Submission/summary.tex"
LEGACY_SUBMISSION = "TableGeneration/Submission/Policy.lean"
LEGACY_SUMMARY = summary_tex.SUMMARY_PATH
CHALLENGE = "forshor-rust-policy"
KIND = "rust-policy"

# Exact shared FAULT_SENTENCES contract (kept identical to scripts/policy_verifier.py).
NOT_A_VERDICT = "the verification could not complete (not a verdict on the policy): "
TOOL_FAILED = "the verification could not complete (a tool failed, not a verdict on the policy): "
DETERMINISTIC_NOTE = (
    "[deterministic: running the same submission again gives the same result; "
    "it is not a verdict on the policy, report it to the maintainers] "
)
VERDICT_PREFIX = "Rejected: "
FAULT_SENTENCES = {
    "limit": NOT_A_VERDICT,
    "tool": TOOL_FAILED,
    "deterministic": NOT_A_VERDICT + DETERMINISTIC_NOTE,
    "verdict": VERDICT_PREFIX,
}
DETAIL_CHARS = 900
NO_RUST_BINARY = "FORSHOR_RUST_BIN must name a verified pinned ForShor-Rust executable"


def check(name: str, ok: bool, details: str) -> Dict[str, str]:
    return {"name": name, "status": "success" if ok else "failure", "details": details}


def stop_detail(fault: str, text: str) -> str:
    return FAULT_SENTENCES[fault] + str(text or "")[:DETAIL_CHARS]


def applies(
    repo: Path,
    get_changed_files: Optional[Callable[[Path], Tuple[bool, List[str], str]]] = None,
) -> bool:
    """True when the repository carries a native `Submission/policy.json` submission.

    When a starter `Submission/policy.json` is tracked on `main` and a diff file list is
    available, a PR that changes only legacy `TableGeneration/Submission/**` paths (without
    touching `Submission/policy.json` or `Submission/summary.tex`) stays on the legacy route.
    """
    path = Path(repo) / RUST_SUBMISSION
    if not (path.is_symlink() or path.is_file()):
        return False
    if get_changed_files is not None:
        ok, files, _ = get_changed_files(repo)
        if ok and files:
            touches_rust = any(f in (RUST_SUBMISSION, RUST_SUMMARY) for f in files)
            touches_legacy = any(
                f == LEGACY_SUBMISSION or f == LEGACY_SUMMARY or f.startswith("TableGeneration/Submission/")
                for f in files
            )
            if touches_legacy and not touches_rust:
                return False
    return True


def allowlist_for(*, legacy_compat: bool) -> Tuple[str, str]:
    if legacy_compat:
        return LEGACY_SUBMISSION, LEGACY_SUMMARY
    return RUST_SUBMISSION, RUST_SUMMARY


def changed_files_and_list(
    get_changed_files: Callable[[Path], Tuple[bool, List[str], str]],
    repo: Path,
    *,
    legacy_compat: bool = False,
) -> Tuple[Dict[str, str], List[str]]:
    """Enforce exact `{Submission/policy.json}` (+ optional `Submission/summary.tex`) or legacy allowlist."""
    sub_path, sum_path = allowlist_for(legacy_compat=legacy_compat)
    ok, files, detail = get_changed_files(repo)
    if not ok:
        return check("changed files", False, stop_detail("tool", f"stage changed files: {detail}")), []
    extra = sorted(f for f in files if f not in (sub_path, sum_path))
    if extra:
        return (
            check(
                "changed files",
                False,
                f"only {sub_path} (and the optional {sum_path}) may change; also changed: " + ", ".join(extra),
            ),
            files,
        )
    if files and sub_path not in files:
        return (
            check(
                "changed files",
                False,
                f"a submission needs a policy: {sum_path} changed but {sub_path} did not. The summary goes with a policy, never alone.",
            ),
            files,
        )
    return check("changed files", True, detail if files else f"{detail} (no file list)"), files


def summary_check(
    repo: Path,
    files: List[str],
    *,
    legacy_compat: bool = False,
) -> Tuple[Dict[str, str], Optional[bytes]]:
    _, sum_path = allowlist_for(legacy_compat=legacy_compat)
    data, why = summary_tex.inspect_file(repo / sum_path)
    if why:
        return check("summary", False, VERDICT_PREFIX + why), None
    if data is None and sum_path in files:
        return (
            check(
                "summary",
                False,
                VERDICT_PREFIX + "summary.tex was deleted or renamed; a submission may only add it or edit it.",
            ),
            None,
        )
    if data is None:
        return check("summary", True, "no summary.tex (optional)"), None
    return (
        check(
            "summary",
            True,
            f"summary.tex: {len(data):,} bytes, sha256 {summary_tex.sha256(data)[:12]}; kept as text, never compiled or run",
        ),
        data,
    )


def render_summary(result: Dict[str, Any]) -> str:
    lines = ["# ForShor-Rust policy submission verification", "", f"Status: **{result['status'].upper()}**", ""]
    pol = result.get("policy")
    if isinstance(pol, dict):
        lines += [
            f"Policy `{str(pol.get('digest', ''))[:12]}`: {pol.get('mode')}, {pol.get('bands')} band(s), "
            f"format `{pol.get('sourceFormat')}`, assurance `{pol.get('assuranceGrade')}`, "
            f"Qualtran agree `{pol.get('qualtranAgree')}`.",
            "",
        ]
    for c in result["checks"]:
        lines.append(f"- **{c['name']}**: {c['status']}. {c['details']}")
    return "\n".join(lines) + "\n"


def _check_source_preflight(repo: Path, *, legacy_compat: bool) -> Tuple[Dict[str, str], Optional[Dict[str, Any]]]:
    sub_rel, _ = allowlist_for(legacy_compat=legacy_compat)
    sub_file = repo / sub_rel
    if sub_file.is_symlink():
        return check("policy-source", False, VERDICT_PREFIX + f"{sub_rel} must be a regular file, not a symbolic link"), None
    if not sub_file.is_file():
        return check("policy-source", False, VERDICT_PREFIX + f"missing required submission file {sub_rel}"), None
    try:
        raw = sub_file.read_bytes()
    except OSError as err:
        return check("verification", False, stop_detail("tool", f"stage policy-source: could not read {sub_rel}: {err}")), None

    try:
        if legacy_compat:
            doc = legacy_lean_bridge.translate_lean_source(raw.decode("utf-8"))
            doc = intake_rust.validate_submission_doc(doc)
        else:
            doc = intake_rust.parse_strict_submission_json(raw)
    except UnicodeDecodeError as err:
        return check("policy-source", False, VERDICT_PREFIX + f"{sub_rel} is not valid UTF-8 (offset {err.start})"), None
    except (intake_rust.StrictSubmissionError, legacy_lean_bridge.LegacyBridgeRejected) as err:
        msg = str(err)
        if msg.startswith(VERDICT_PREFIX):
            msg = msg[len(VERDICT_PREFIX):]
        return check("policy-source", False, VERDICT_PREFIX + msg[:DETAIL_CHARS]), None

    if doc["board"] == "compose":
        n_mods = len(doc["modules"])
        detail = f"parsed {sub_rel} (compose, {n_mods} module(s), zero Lean)"
    else:
        req = doc["request"]
        detail = f"parsed {sub_rel} ({doc['board']}, {req['mode']}, {len(req['bands'])} band(s), zero Lean)"
    return (
        check(
            "policy-source",
            True,
            detail,
        ),
        doc,
    )


def run(
    repo: Path,
    out_dir: Path,
    *,
    get_changed_files: Callable[[Path], Tuple[bool, List[str], str]],
    env: Optional[Dict[str, str]] = None,
    intake: Optional[List[str]] = None,
    preflight: bool = False,
    legacy_compat: bool = False,
) -> int:
    """Verify a ForShor-Rust submission (`Submission/policy.json` or `--legacy-compat` `Policy.lean`)."""
    env = dict(os.environ if env is None else env)
    repo, out_dir = Path(repo).resolve(), Path(out_dir).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)

    result_path = out_dir / "intake-result.json"
    receipt_path = out_dir / "verification.json"
    report_path = out_dir / "table-generation-submission-result.json"
    result_path.unlink(missing_ok=True)
    receipt_path.unlink(missing_ok=True)
    report_path.unlink(missing_ok=True)

    sub_rel, sum_rel = allowlist_for(legacy_compat=legacy_compat)
    first, files = changed_files_and_list(get_changed_files, repo, legacy_compat=legacy_compat)
    checks: List[Dict[str, str]] = [first]
    policy_summary: Optional[Dict[str, Any]] = None
    summary_data: Optional[bytes] = None

    if first["status"] == "success":
        found, summary_data = summary_check(repo, files, legacy_compat=legacy_compat)
        if summary_data is not None or found["status"] != "success":
            checks.append(found)

    if all(c["status"] == "success" for c in checks):
        src_chk, _ = _check_source_preflight(repo, legacy_compat=legacy_compat)
        checks.append(src_chk)

    if all(c["status"] == "success" for c in checks) and not preflight:
        rust_bin = env.get("FORSHOR_RUST_BIN", "").strip()
        if intake is None and (not rust_bin or not Path(rust_bin).is_file()):
            checks.append(check("verification", False, stop_detail("tool", NO_RUST_BINARY)))
        else:
            cmd = list(intake) if intake is not None else [
                sys.executable,
                "-B",
                str(REPO_ROOT / "evaluation" / "rust_v2" / "intake_rust.py"),
            ]
            cmd += [
                "--verify-only",
                "--policy",
                str(repo / sub_rel),
                "--login",
                env.get("TABLE_GEN_LOGIN") or "local-check",
                "--verification-out",
                str(receipt_path),
                "--out",
                str(result_path),
            ]
            if rust_bin:
                cmd += ["--binary", rust_bin]
            if legacy_compat:
                cmd += ["--legacy-compat"]
            if summary_data is not None:
                cmd += ["--summary", str(repo / sum_rel)]
            if env.get("FORSHOR_RUST_CATALOG"):
                cmd += ["--catalog", env["FORSHOR_RUST_CATALOG"]]
            if env.get("FORSHOR_RUST_SEAL_KEY_FILE"):
                cmd += ["--seal-key-file", env["FORSHOR_RUST_SEAL_KEY_FILE"]]

            try:
                with open(out_dir / "rust-verifier.log", "w", encoding="utf-8") as log:
                    proc = subprocess.run(cmd, cwd=repo, env=env, stdout=log, stderr=subprocess.STDOUT)
            except OSError as err:
                got: Dict[str, Any] = {"failed": True, "error": f"could not start rust intake: {err}"}
            else:
                try:
                    got = json.loads(result_path.read_text(encoding="utf-8"))
                except (OSError, ValueError):
                    got = {"failed": True, "error": f"rust intake wrote no usable result (exit {proc.returncode})"}
                if not isinstance(got, dict):
                    got = {"failed": True, "error": f"rust intake result is not an object (exit {proc.returncode})"}
                elif got.get("verified") and (proc.returncode != 0 or not receipt_path.is_file()):
                    got = {"failed": True, "error": f"rust intake reported verified without exit 0 and verification.json (exit {proc.returncode})"}

            if got.get("verified") and summary_data is not None:
                try:
                    carried = json.loads(receipt_path.read_text(encoding="utf-8")).get("summarySha256")
                except (OSError, ValueError, AttributeError):
                    carried = None
                if carried != summary_tex.sha256(summary_data):
                    got = {"failed": True, "error": "verification does not carry the summary that was checked"}

            if got.get("verified"):
                policy_summary = got["policy"]
                checks.append(
                    check(
                        "rust-policy",
                        True,
                        f"ForShor-Rust Verus + Qualtran check accepted ({policy_summary['mode']}, "
                        f"{policy_summary['bands']} band(s), assurance {policy_summary.get('assuranceGrade', 'S5')})",
                    )
                )
            elif got.get("refused"):
                reason = str(got.get("reason") or "refused")
                if reason.startswith(VERDICT_PREFIX):
                    reason = reason[len(VERDICT_PREFIX):]
                checks.append(check(str(got.get("stage") or "rust-intake"), False, VERDICT_PREFIX + reason[:DETAIL_CHARS]))
            elif got.get("failed") and got.get("stage") in ("memory", "timeout"):
                checks.append(check(str(got["stage"]), False, stop_detail("limit", str(got.get("error") or "limit reached"))))
            elif got.get("deterministic"):
                checks.append(check("verification", False, stop_detail("deterministic", str(got.get("error") or ""))))
            else:
                checks.append(check("verification", False, stop_detail("tool", str(got.get("error") or "tool failed"))))

    ok = all(c["status"] == "success" for c in checks)
    if not ok:
        receipt_path.unlink(missing_ok=True)

    result: Dict[str, Any] = {
        "schema_version": 1,
        "challenge": CHALLENGE,
        "kind": KIND,
        "legacyCompat": legacy_compat,
        "phase": "preflight" if preflight else "full",
        "status": "success" if ok else "failure",
        "checks": checks,
        "policy": policy_summary,
        "verification": "verification.json" if (ok and not preflight) else None,
        "summary": (
            {"sha256": summary_tex.sha256(summary_data), "bytes": len(summary_data)}
            if summary_data is not None
            else None
        ),
        "metadata": {
            key: env.get(var, "")
            for key, var in {
                "repository": "GITHUB_REPOSITORY",
                "run_id": "GITHUB_RUN_ID",
                "run_attempt": "GITHUB_RUN_ATTEMPT",
                "pr_number": "TABLE_GEN_PR_NUMBER",
                "head_sha": "TABLE_GEN_HEAD_SHA",
                "base_sha": "TABLE_GEN_BASE_SHA",
            }.items()
        },
    }
    report_path.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    (out_dir / "table-generation-summary.md").write_text(render_summary(result), encoding="utf-8")
    print(f"rust verifier: {result['status']}")
    return 0 if ok else 1

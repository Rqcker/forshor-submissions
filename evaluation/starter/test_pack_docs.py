#!/usr/bin/env python3
"""No stale reference survives in what a participant reads. Usage: python test_pack_docs.py PACK_DIR  (the built forshor-challenge-starter/)."""
from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path

STALE = ["FastMultiplication", "qubitCount", "f9adbe9", "10fe620", "run.sh", "probe-scan", "<LIB>", "PTP suite", "ptp-suite", "policy-mirror",
         "November 1 to December 1", "static-layout formula at exact widths", "sto_site",
         "courtneyjzapata", "port/forshor-21e129a", "ShorTableOptimization_temp", "interim STO fork", "harness/ptp-fast-report",
         "STO mirror", "STO policy mirror", "STO's table contract", "GeneratorPolicy"]
ALLOWED = {"harness/policy_to_template.py": ["FastMultiplication", "qubitCount"]}

NATIVE_TEMPLATES = (
    "templates/pp_submission.json",
    "templates/ptp_submission.json",
    "templates/full_design_submission.json",
    "templates/tree_submission.json",
    "templates/ancilla_free_submission.json",
    "templates/compose_extended_submission.json",
    "templates/compose_on_entry_submission.json",
)

PRIVATE_NOTE = re.compile(r"\b20\d\d-\d\d-\d\d\b|\bOption [A-Z]\b|by decision|Resource_Lab|\b[A-Z]-\d\d\b|\bused to\b|\bno longer\b|\bcurrently\b|\bpreviously\b|\bformerly\b"
                          r"|/Users/|~/|forshor-site|ForShor_Integration|APPLY_PLAN|the maintainer decided")
NAMED_NOT_TRACKED = {
    "TableGeneration/Submission/summary.tex",
    "TableGeneration/Submission/Policy/",
    "artifacts/forshor/verification/table-generation-summary.md",
    "Submission/policy.json",
    "Submission/summary.tex",
}
NOT_PATHS = {"submission/...", "zapatacomputing/forshor-submissions", "zapatacomputing/ForShor-Rust"}

WINDOWED_SECTION = "### Windowed Order Finding and Composable Design"
WINDOWED_NEEDS = ("namespace WindowedSubmission", "def submittedWindows : List (Nat × Nat)", "submittedPPProvider", "submittedPTPProvider",
                  "submittedShiftedAdd", "submittedSynthesis", "submittedReadout", "R:window-width", "./forshor windowed-check --composable-price",
                  "/#window-schedule")

FORBIDDEN_OBJECTIVE_TERMS = re.compile(
    r"\b(?:rsa|crypt\w*|cipher\w*|decrypt\w*|encrypt\w*|crack\w*|"
    r"post[- ]quantum|pqc|nist|key[- ]recover\w*|private[- ]key|"
    r"public[- ]key|factoring|factorization)\b|end-to-end T\b",
    re.I,
)


def check_pack_docs(pack: Path, *, require_references: bool = True) -> list[str]:
    pack = Path(pack)
    bad: list[str] = []
    for f in sorted(pack.rglob("*")):
        rel = str(f.relative_to(pack))
        if not f.is_file() or rel.startswith("engine/") or rel.startswith("examples/expected/") or rel.startswith("examples/expected_rust/") or rel == "MANIFEST.json" or f.suffix in {".zip", ".pyc", ".json"}:
            continue
        text = f.read_text(errors="ignore")
        for w in STALE:
            if w in text and w not in ALLOWED.get(rel, []):
                bad.append(f"{rel}: {w!r}")
    for f in sorted(pack.rglob("*.md")):
        rel = str(f.relative_to(pack))
        if rel.startswith("engine/"):
            continue
        for n, line in enumerate(f.read_text(encoding="utf-8").splitlines(), 1):
            if line.endswith("|") and not line.startswith("|") and not line.startswith(("`", " ", ">", "-", "*")):
                bad.append(f"{rel}:{n}: a table row that does not start with '|' (an orphan fragment): {line[:60]!r}")
    for f in sorted(pack.rglob("*.lean")):
        rel = str(f.relative_to(pack))
        if not rel.startswith("engine/") and not (f.name == "Policy.lean" or f.name.endswith(".Policy.lean")):
            bad.append(f"{rel}: a Lean file in the pack that is not named Policy.lean")
    if not (pack / "templates" / "Policy.lean").exists():
        bad.append("templates/Policy.lean is missing")
    for rel_tpl in NATIVE_TEMPLATES:
        tpl = pack / rel_tpl
        if not tpl.is_file():
            bad.append(f"{rel_tpl} is missing")
        else:
            try:
                parsed = json.loads(tpl.read_text(encoding="utf-8"))
                board_v = parsed.get("board")
                if board_v == "compose":
                    if not isinstance(parsed.get("modules"), dict) or not isinstance(parsed.get("use"), dict):
                        bad.append(f"{rel_tpl}: compose template missing valid modules/use")
                elif board_v not in ("pp", "ptp", "full") or not isinstance(parsed.get("request"), dict):
                    bad.append(f"{rel_tpl}: missing valid board/request")
            except (OSError, json.JSONDecodeError) as e:
                bad.append(f"{rel_tpl}: invalid JSON ({e})")
    pin_path = pack / "forshor-rust.pin.json"
    if not pin_path.is_file():
        bad.append("forshor-rust.pin.json is missing")
    else:
        pin = json.loads(pin_path.read_text(encoding="utf-8"))
        if pin.get("repo") != "https://github.com/zapatacomputing/ForShor-Rust":
            bad.append("forshor-rust.pin.json does not point to https://github.com/zapatacomputing/ForShor-Rust")
    ver_md = pack / "harness" / "VERIFICATION.md"
    if not ver_md.is_file():
        bad.append("harness/VERIFICATION.md is missing")
    else:
        ver_text = ver_md.read_text(encoding="utf-8")
        for need in ("https://github.com/zapatacomputing/ForShor-Rust", "Verus", "CompiledCircuitIrBloq", "forshor --seal", "forshor --verify"):
            if need not in ver_text:
                bad.append(f"harness/VERIFICATION.md does not say {need!r}")
    lean_md = pack / "harness" / "LEAN_CHECKS.md"
    if not lean_md.is_file() or "[LEGACY EPOCH ab1f8887b1b50e56 ARCHIVE]" not in lean_md.read_text(encoding="utf-8"):
        bad.append("harness/LEAN_CHECKS.md is missing the [LEGACY EPOCH ab1f8887b1b50e56 ARCHIVE] header")
    PROSE = [f for f in sorted(pack.rglob("*")) if f.is_file() and f.suffix in {".md", ".lean"} and not str(f.relative_to(pack)).startswith("engine/")]
    for w in ("PolicyTemplate.lean`; you", "k ≤ 6 is the supported", "1 < k ≤ 6", "1 < k <= 6", "2 ≤ k ≤ 6"):
        for f in PROSE:
            if w in f.read_text(encoding="utf-8"):
                bad.append(f"{f.relative_to(pack)}: {w!r}")
    template_lean = (pack / "templates" / "Policy.lean").read_text(encoding="utf-8") if (pack / "templates" / "Policy.lean").exists() else ""
    for need in ("2 ≤ k ≤ 8", "--balanced"):
        if need not in template_lean:
            bad.append(f"templates/Policy.lean does not say {need!r}")
    for f in sorted(pack.rglob("*")):
        if f.is_file() and f.suffix not in {".zip", ".pyc"}:
            text = f.read_text(errors="ignore")
            for w in ("/Users/", "~/Desktop", "/home/"):
                if w in text:
                    bad.append(f"{f.relative_to(pack)}: a local path ({w!r})")
    template = pack / "examples" / "summary.tex"
    if not template.is_file():
        bad.append("examples/summary.tex (the summary template) is missing")
    else:
        raw = template.read_bytes()
        try:
            text = raw.decode("utf-8")
        except UnicodeDecodeError:
            text = ""
            bad.append("examples/summary.tex is not UTF-8")
        if not raw.strip() or len(raw) > 102400:
            bad.append("examples/summary.tex is empty or above the 100 KiB limit")
        if any(c not in "\t\n\r" and ord(c) < 32 or 127 <= ord(c) < 160 for c in text):
            bad.append("examples/summary.tex has a control character")
        for w in ("\\write18", "\\input{", "\\include{", "\\openin", "\\openout", "\\usepackage{minted}", "shell-escape"):
            if w in text:
                bad.append(f"examples/summary.tex uses {w!r}: the template must be self-contained and harmless")
        if "Parallel sequences appendix of Kahanamoku-Meyer and Yao (2024)" not in text:
            bad.append("examples/summary.tex does not cite the tables in the Parallel sequences appendix of Kahanamoku-Meyer and Yao (2024)")
    skill = (pack / "SKILL.md").read_text(encoding="utf-8")
    for name in ("README.md", "SKILL.md", "AGENT_RULES.md", "SUBMISSION_FORMAT.md"):
        text = (pack / name).read_text(encoding="utf-8")
        for phrase in ("quantum circuit optimization", "multiplicative group of integers modulo N", "Q × T"):
            if phrase.casefold() not in text.casefold():
                bad.append(f"{name}: missing challenge objective {phrase!r}")
    for name in ("README.md", "SKILL.md", "AGENT_RULES.md", "SUBMISSION_FORMAT.md", "harness/VERIFICATION.md"):
        p = pack / name
        if p.is_file() and (hit := FORBIDDEN_OBJECTIVE_TERMS.search(p.read_text(encoding="utf-8"))):
            bad.append(f"{name}: keep the objective focused on single-run circuit costs (forbidden term {hit.group(0)!r})")
    for need in ("Submission/policy.json", "Submission/summary.tex", "TableGeneration/Submission/summary.tex", "Optional LaTeX Summary", "100 KiB", "UTF-8", "Nothing compiles, renders or runs it", "a submission needs a policy", "examples/summary.tex", "zapatacomputing/ForShor-Rust", "phaseProductEntry"):
        if need not in skill:
            bad.append(f"SKILL.md does not say {need!r}")
    for old_way in ("Optional LaTeX Notes", "/-! ... -/", "notes live inside that file", "A separate `.tex`"):
        for f in sorted(pack.rglob("*.md")):
            if not str(f.relative_to(pack)).startswith("engine/") and old_way in f.read_text(encoding="utf-8"):
                bad.append(f"{f.relative_to(pack)}: {old_way!r} (the optional summary is the separate summary.tex)")
    for f in sorted(pack.rglob("*.md")):
        if not str(f.relative_to(pack)).startswith("engine/") and "the only file a pull request may change" in f.read_text(encoding="utf-8"):
            bad.append(f"{f.relative_to(pack)}: still says Policy.lean is the only file a pull request may change")
    for name in ("SKILL.md", "SUBMISSION_FORMAT.md"):
        text = (pack / name).read_text(encoding="utf-8")
        for need in ("Rejected: proof check failed", "Stopped: memory limit reached", "Stopped: time limit reached", "Verification could not complete", "Verification stopped (deterministic)"):
            if need not in text:
                bad.append(f"{name} does not say {need!r}")
    manifest = json.loads((pack / "MANIFEST.json").read_text(encoding="utf-8")) if (pack / "MANIFEST.json").exists() else {"files": []}
    if manifest["files"] and "examples/summary.tex" not in {x["path"] for x in manifest["files"]}:
        bad.append("MANIFEST.json does not list examples/summary.tex")
    REPO = Path(__file__).resolve().parents[2]
    rules_doc = pack / "AGENT_RULES.md"
    if not rules_doc.is_file():
        bad.append("AGENT_RULES.md is missing from the pack")
    else:
        rules_text = rules_doc.read_text(encoding="utf-8")
        if (hit := PRIVATE_NOTE.search(rules_text)):
            bad.append(f"AGENT_RULES.md carries a private note: {hit.group(0)!r}")
        ids = re.findall(r"^- \*\*RULE-(\d+)\*\*", rules_text, re.M)
        if not ids or ids != [f"{n:03d}" for n in range(1, len(ids) + 1)]:
            bad.append("AGENT_RULES.md: the rule ids RULE-001, RULE-002, ... are not sequential")
        for cited in sorted(set(re.findall(r"\(RULE-(\d+)\)", rules_text)) - set(ids)):
            bad.append(f"AGENT_RULES.md cites RULE-{cited}, which does not exist")
        for need in ("## Warnings", "## Glossary", "## Before you submit"):
            if need not in rules_text:
                bad.append(f"AGENT_RULES.md has no {need!r} section")
        for name in ("README.md", "SKILL.md"):
            if "AGENT_RULES.md" not in (pack / name).read_text(encoding="utf-8"):
                bad.append(f"{name} does not point to AGENT_RULES.md")
        tracked = subprocess.run(["git", "ls-files"], cwd=REPO, capture_output=True, text=True, check=True).stdout.split("\n")
        repo_files = [REPO / "forshor"] + [REPO / t for t in tracked if t.endswith((".py", ".js", ".md", ".lean")) and not t.startswith(("evaluation/engine/", "evaluation/starter/pack/engine/")) and Path(t).name != "AGENT_RULES.md" and (REPO / t).is_file()]
        repo_text = "\n".join(f.read_text(errors="ignore") for f in repo_files)
        pack_text = "\n".join(f.read_text(errors="ignore") for f in sorted(pack.rglob("*")) if f.is_file() and f.suffix in {".py", ".md", ".lean"} and f.name != "AGENT_RULES.md" and not str(f.relative_to(pack)).startswith("engine/"))
        everything = repo_text + "\n" + pack_text
        names_in_pack = {f.name for f in pack.rglob("*") if f.is_file()}
        names_in_repo = {Path(t).name for t in tracked}
        for ref in sorted(set(re.findall(r"`R:([a-z][a-z0-9-]*)`", rules_text))):
            if f"R:{ref}" not in everything:
                bad.append(f"AGENT_RULES.md: the refusal id R:{ref} is not in the pack or the repository")
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        import agent_rules_check
        bad += [f"AGENT_RULES.md: {p}" for p in agent_rules_check.problems(rules_text, REPO)]
        for token in sorted(set(re.findall(r"`([^`\n]+)`", rules_text))):
            command = re.match(r"(\./forshor|python starter\.py) ([a-z-]+)((?: --[a-z-]+)*)", token)
            if command:
                tool, sub, flags = command.groups()
                source = (REPO / "forshor").read_text(encoding="utf-8") if tool == "./forshor" else (pack / "starter.py").read_text(encoding="utf-8")
                if not re.search(rf"""['"]{sub}['"]""", source):
                    bad.append(f"AGENT_RULES.md: {tool} has no command {sub!r}")
                for flag in flags.split():
                    if flag not in source and flag.replace("--", "") not in source.replace("-", "_"):
                        bad.append(f"AGENT_RULES.md: {tool} {sub} has no option {flag!r}")
                continue
            if not re.fullmatch(r"[A-Za-z0-9_./-]+", token) or token.startswith(".") or token.startswith("ForShor.") or token.count("/") == 0 and not token.endswith((".lean", ".py", ".md", ".tex", ".json")):
                continue
            if "/" not in token:
                if token not in names_in_pack and token not in names_in_repo:
                    bad.append(f"AGENT_RULES.md names the file {token!r}, which is not in the pack or the repository")
            elif token in NOT_PATHS:
                continue
            elif token in NAMED_NOT_TRACKED:
                if token not in everything and token.rstrip("/") not in everything:
                    bad.append(f"AGENT_RULES.md names the path {token!r}, which no harness file names")
            elif not ((pack / token).exists() or (REPO / token).exists()):
                bad.append(f"AGENT_RULES.md names the path {token!r}, which is not in the pack or the repository")
    if WINDOWED_SECTION not in skill:
        bad.append(f"SKILL.md has no {WINDOWED_SECTION!r} section")
    else:
        section = skill.split(WINDOWED_SECTION, 1)[1]
        for need in WINDOWED_NEEDS:
            if need not in section:
                bad.append(f"SKILL.md windowed section does not say {need!r}")
    if require_references and not (pack / "references" / "windowed-reference.json").is_file():
        bad.append("references/windowed-reference.json (named by SKILL.md) is missing from the pack")
    return bad


def test_source_pack_docs_and_agent_rules():
    """Pytest entry point verifying pack source docs and AGENT_RULES.md completeness."""
    pack_src = Path(__file__).resolve().parent / "pack"
    bad = check_pack_docs(pack_src, require_references=False)
    assert not bad, "\n".join(bad)


def main(argv=None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if len(args) != 1:
        print("Usage: python test_pack_docs.py PACK_DIR", file=sys.stderr)
        return 2
    bad = check_pack_docs(Path(args[0]))
    print(f"{len(bad)} stale references")
    for b in bad:
        print("  ", b)
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())

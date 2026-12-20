#!/usr/bin/env python3
"""No stale reference survives in what a participant reads. Usage: python test_pack_docs.py PACK_DIR  (the built forshor-challenge-starter/)."""
import json
import re
import subprocess
import sys
from pathlib import Path

STALE = ["FastMultiplication", "qubitCount", "f9adbe9", "10fe620", "run.sh", "probe-scan", "<LIB>", "PTP suite", "ptp-suite", "policy-mirror",
         "November 1 to December 1", "static-layout formula at exact widths", "sto_site",
         "courtneyjzapata", "port/forshor-21e129a", "ShorTableOptimization_temp", "interim STO fork", "harness/ptp-fast-report",
         "STO mirror", "STO policy mirror", "STO's table contract", "GeneratorPolicy"]   # the participant-facing name is "policy check", never "STO"
ALLOWED = {"harness/policy_to_template.py": ["FastMultiplication", "qubitCount"]}   # a comment saying the name does not exist
pack = Path(sys.argv[1])
bad = []
for f in sorted(pack.rglob("*")):
    rel = str(f.relative_to(pack))
    if not f.is_file() or rel.startswith("engine/") or rel.startswith("examples/expected/") or rel == "MANIFEST.json" or f.suffix in {".zip", ".pyc", ".json"}:   # .json: data (a ForShor-printed document's own text)
        continue
    text = f.read_text(errors="ignore")
    for w in STALE:
        if w in text and w not in ALLOWED.get(rel, []):
            bad.append(f"{rel}: {w!r}")
for f in sorted(pack.rglob("*.md")):
    rel = str(f.relative_to(pack))
    if rel.startswith("engine/"):
        continue
    for n, line in enumerate(f.read_text().splitlines(), 1):
        if line.endswith("|") and not line.startswith("|") and not line.startswith(("`", " ", ">", "-", "*")):
            bad.append(f"{rel}:{n}: a table row that does not start with '|' (an orphan fragment): {line[:60]!r}")
# the submission file is `Policy.lean`: no file called PolicyTemplate*.lean may ship, and every shipped .lean example must be named Policy.lean or end in .Policy.lean
for f in sorted(pack.rglob("*.lean")):
    rel = str(f.relative_to(pack))
    if not rel.startswith("engine/") and not (f.name == "Policy.lean" or f.name.endswith(".Policy.lean")):
        bad.append(f"{rel}: a Lean file in the pack that is not named Policy.lean")
if not (pack / "templates" / "Policy.lean").exists():
    bad.append("templates/Policy.lean is missing")
# the pack never says the file is submitted as PolicyTemplate.lean, and never quotes a k <= 6 limit.
# `templates/Policy.lean` carries the same limits in prose, so the scan covers the pack's Lean files too.
PROSE = [f for f in sorted(pack.rglob("*")) if f.is_file() and f.suffix in {".md", ".lean"} and not str(f.relative_to(pack)).startswith("engine/")]
for w in ("PolicyTemplate.lean`; you", "k ≤ 6 is the supported", "1 < k ≤ 6", "1 < k <= 6", "2 ≤ k ≤ 6"):
    for f in PROSE:
        if w in f.read_text():
            bad.append(f"{f.relative_to(pack)}: {w!r}")
# the shipped PhaseProduct template states this challenge's submission limits and the document the board prices
template_lean = (pack / "templates" / "Policy.lean").read_text() if (pack / "templates" / "Policy.lean").exists() else ""
for need in ("2 ≤ k ≤ 8", "--balanced"):
    if need not in template_lean:
        bad.append(f"templates/Policy.lean does not say {need!r}")
# no file of the pack (engine data and examples included) names the machine the pack was built on
for f in sorted(pack.rglob("*")):
    if f.is_file() and f.suffix not in {".zip", ".pyc"}:
        text = f.read_text(errors="ignore")
        for w in ("/Users/", "~/Desktop", "/home/joshua"):
            if w in text:
                bad.append(f"{f.relative_to(pack)}: a local path ({w!r})")
# the optional LaTeX summary: a separate file `TableGeneration/Submission/summary.tex`, never a comment inside Policy.lean, and the template is a valid one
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
skill = (pack / "SKILL.md").read_text()
for name in ("README.md", "SKILL.md", "AGENT_RULES.md", "SUBMISSION_FORMAT.md"):
    text = (pack / name).read_text()
    for phrase in ("quantum circuit optimization", "multiplicative group of integers modulo N", "Q × T"):
        if phrase.casefold() not in text.casefold():
            bad.append(f"{name}: missing challenge objective {phrase!r}")
    if re.search(r"\b(?:factoring|factorization|RSA)\b|end-to-end T\b", text, re.I):
        bad.append(f"{name}: keep the objective focused on single-run circuit costs")
for need in ("TableGeneration/Submission/summary.tex", "Optional LaTeX Summary", "100 KiB", "UTF-8", "Nothing compiles, renders or runs it", "a submission needs a policy", "examples/summary.tex"):
    if need not in skill:
        bad.append(f"SKILL.md does not say {need!r}")
for old_way in ("Optional LaTeX Notes", "/-! ... -/", "notes live inside that file", "A separate `.tex`"):
    for f in sorted(pack.rglob("*.md")):
        if not str(f.relative_to(pack)).startswith("engine/") and old_way in f.read_text():
            bad.append(f"{f.relative_to(pack)}: {old_way!r} (the optional summary is the separate summary.tex)")
for f in sorted(pack.rglob("*.md")):
    if not str(f.relative_to(pack)).startswith("engine/") and "the only file a pull request may change" in f.read_text():
        bad.append(f"{f.relative_to(pack)}: still says Policy.lean is the only file a pull request may change")
# a failed check is one of four classes, with the same words as the PR comment and the CLI
for name in ("SKILL.md", "SUBMISSION_FORMAT.md"):
    text = (pack / name).read_text()
    for need in ("Rejected: proof check failed", "Stopped: memory limit reached", "Stopped: time limit reached", "Verification could not complete", "Verification stopped (deterministic)"):
        if need not in text:
            bad.append(f"{name} does not say {need!r}")
manifest = json.loads((pack / "MANIFEST.json").read_text()) if (pack / "MANIFEST.json").exists() else {"files": []}
if manifest["files"] and "examples/summary.tex" not in {x["path"] for x in manifest["files"]}:
    bad.append("MANIFEST.json does not list examples/summary.tex")
# AGENT_RULES.md: the agent's list of the harness rules. It ships, carries no private note, numbers its rules without a gap, and cites only
# files, commands and `R:` refusal ids that exist in the pack or in this repository.
REPO = Path(__file__).resolve().parents[2]
PRIVATE_NOTE = re.compile(r"\b20\d\d-\d\d-\d\d\b|\bOption [A-Z]\b|by decision|Resource_Lab|\b[A-Z]-\d\d\b|\bused to\b|\bno longer\b|\bcurrently\b|\bpreviously\b|\bformerly\b"
                          r"|/Users/|~/|forshor-site|ForShor_Integration|APPLY_PLAN|the maintainer decided")
#: Paths the document names that are not files of this repository: the optional second submission file, the helper directory the
#: gate refuses, and the report the local check writes. Each must still be named by the harness code or docs.
NAMED_NOT_TRACKED = {"TableGeneration/Submission/summary.tex", "TableGeneration/Submission/Policy/", "artifacts/forshor/verification/table-generation-summary.md"}
#: Slash names that are not paths: the prefix of the branch that `./forshor submit` pushes, and the GitHub repository of the challenge.
NOT_PATHS = {"submission/...", "zapatacomputing/forshor-submissions"}
rules_doc = pack / "AGENT_RULES.md"
if not rules_doc.is_file():
    bad.append("AGENT_RULES.md is missing from the pack")
else:
    rules_text = rules_doc.read_text()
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
        if "AGENT_RULES.md" not in (pack / name).read_text():
            bad.append(f"{name} does not point to AGENT_RULES.md")
    tracked = subprocess.run(["git", "ls-files"], cwd=REPO, capture_output=True, text=True, check=True).stdout.split("\n")
    repo_files = [REPO / "forshor"] + [REPO / t for t in tracked if t.endswith((".py", ".js", ".md", ".lean")) and not t.startswith(("evaluation/engine/", "evaluation/starter/pack/engine/")) and Path(t).name != "AGENT_RULES.md" and (REPO / t).is_file()]   # the document never vouches for itself
    repo_text = "\n".join(f.read_text(errors="ignore") for f in repo_files)
    pack_text = "\n".join(f.read_text(errors="ignore") for f in sorted(pack.rglob("*")) if f.is_file() and f.suffix in {".py", ".md", ".lean"} and f.name != "AGENT_RULES.md" and not str(f.relative_to(pack)).startswith("engine/"))
    everything = repo_text + "\n" + pack_text
    names_in_pack = {f.name for f in pack.rglob("*") if f.is_file()}
    names_in_repo = {Path(t).name for t in tracked}
    for ref in sorted(set(re.findall(r"`R:([a-z][a-z0-9-]*)`", rules_text))):
        if f"R:{ref}" not in everything:
            bad.append(f"AGENT_RULES.md: the refusal id R:{ref} is not in the pack or the repository")
    # Completeness: every `R:` id that the code can emit is in the document, the document names no other id, and the limits are the code's numbers.
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import agent_rules_check
    bad += [f"AGENT_RULES.md: {p}" for p in agent_rules_check.problems(rules_text, REPO)]
    for token in sorted(set(re.findall(r"`([^`\n]+)`", rules_text))):
        command = re.match(r"(\./forshor|python starter\.py) ([a-z-]+)((?: --[a-z-]+)*)", token)
        if command:
            tool, sub, flags = command.groups()
            source = (REPO / "forshor").read_text() if tool == "./forshor" else (pack / "starter.py").read_text()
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
# The windowed order-finding section ships in the skill: its heading, the declaration and every design selector, and the
# local commands. The site serves this SKILL.md, so a pack without the section would drop it from the site as well.
WINDOWED_SECTION = "### Windowed Order Finding and Composable Design"
WINDOWED_NEEDS = ("namespace WindowedSubmission", "def submittedWindows : List (Nat × Nat)", "submittedPPProvider", "submittedPTPProvider",
                  "submittedShiftedAdd", "submittedSynthesis", "submittedReadout", "R:window-width", "./forshor windowed-check --composable-price",
                  "/#window-schedule")
if WINDOWED_SECTION not in skill:
    bad.append(f"SKILL.md has no {WINDOWED_SECTION!r} section")
else:
    section = skill.split(WINDOWED_SECTION, 1)[1]
    for need in WINDOWED_NEEDS:
        if need not in section:
            bad.append(f"SKILL.md windowed section does not say {need!r}")
if not (pack / "references" / "windowed-reference.json").is_file():
    bad.append("references/windowed-reference.json (named by SKILL.md) is missing from the pack")
print(f"{len(bad)} stale references")
for b in bad:
    print("  ", b)
sys.exit(1 if bad else 0)

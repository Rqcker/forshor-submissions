"""Completeness checks for `pack/AGENT_RULES.md`: every `R:` id that the code can emit is in the document, the document names no other id,
and the limits that the document states are the numbers in the code. The code is the source: a change of an id or a limit in the code fails
a test until the document follows.

Used by `test_pack_docs.py` (on the built pack) and by `scripts/ci/test_docs.py` (on the repository file)."""
import ast
import json
import re
import subprocess
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
DOC = "evaluation/starter/pack/AGENT_RULES.md"

#: A refusal id. A trailing `*`, `{` or `-` means a pattern or a family name in prose, not an id.
ID = re.compile(r"R:([a-z][a-z0-9-]*[a-z0-9])(?![a-z0-9*{-])")
#: The code that can emit a refusal id: the source gate, the verifier, the intake, the archive, and every module of the export (not its tests).
CODE_FILES = ("scripts/ci/policy_source.py", "evaluation/intake_v2.py", "evaluation/archive_policy.py", "scripts/policy_verifier.py")
CODE_DIR = "evaluation/export_v2/"


def code_paths(root=REPO):
    tracked = subprocess.run(["git", "ls-files", *CODE_FILES, CODE_DIR], cwd=root, capture_output=True, text=True, check=True).stdout.split()
    return [p for p in tracked if p.endswith(".py") and "/pytests/" not in p and not Path(p).name.startswith("test_")]


def emitted_ids(root=REPO):
    ids = set()
    for path in code_paths(root):
        ids.update(ID.findall((Path(root) / path).read_text(encoding="utf-8")))
    return ids


def doc_ids(text):
    return set(ID.findall(text))


def _read(root, path):
    return (Path(root) / path).read_text(encoding="utf-8")


def _number(root, path, name):
    """The value of the module constant `name = ...` in `path`, read as text (nothing is imported or run)."""
    match = re.search(rf"^{name}\s*=\s*(.+?)\s*(?:#.*)?$", _read(root, path), re.M)
    if match is None:
        raise KeyError(f"{path} has no constant {name}")
    return _evaluate(match.group(1).replace("_", ""))


def _evaluate(expression):
    def walk(node):
        if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
            return node.value
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Mult):
            return walk(node.left) * walk(node.right)
        raise ValueError(f"not a plain number: {expression}")
    return walk(ast.parse(expression, mode="eval").body)


def _first(root, path, pattern):
    match = re.search(pattern, _read(root, path), re.S)
    if match is None:
        raise KeyError(f"{path} has no text that matches {pattern!r}")
    return match.group(1)


def limits(root=REPO):
    """`{label of a row of the limits table: the start of its value cell}`, from the code."""
    quota = json.loads(_read(root, "scripts/ci/submission-limits.json"))
    workflow = ".github/workflows/table-generation-submission.yml"
    stage = _first(root, workflow, r"POLICY_STAGE_TIMEOUT: [^\n]*?\|\| .(\d+).")
    mirror = _first(root, workflow, r"POLICY_MIRROR_TIMEOUT: [^\n]*?\|\| .(\d+).")
    verify = _first(root, workflow, r"name: Verify submission with Lean.*?timeout-minutes: (\d+)")
    publish = _first(root, ".github/workflows/publish-results.yml", r"  publish:.*?timeout-minutes: (\d+)")
    memory = _first(root, "evaluation/export_v2/evidence.py", r"def run_mirror\(.*?cap_gb: float = ([0-9.]+)")
    policy_bytes = int(_number(root, "scripts/ci/policy_source.py", "MAX_BYTES"))
    summary_bytes = int(_number(root, "evaluation/summary_tex.py", "MAX_BYTES"))
    bands = int(_number(root, "evaluation/intake_v2.py", "MAX_POLICY_BANDS"))
    arity = int(_number(root, "evaluation/intake_v2.py", "MAX_FORSHOR_K"))
    openers = int(_number(root, "scripts/ci/policy_source.py", "MAX_ATTRIBUTE_OPENERS"))
    slot = int(_number(root, "scripts/memcap.py", "SLOT_WAIT_DEFAULT"))
    return {
        "`Policy.lean` size": f"{policy_bytes:,} bytes",
        "`summary.tex` size": f"{summary_bytes:,} bytes",
        "Bands in one policy, tested after the build": f"1 to {bands}",
        "`k` of one band, tested after the build": f"2 to {arity}",
        "`@[` openers in one file, counted on the raw text": f"At most {openers}",
        "Hosted checks active for one account": str(quota["active"]),
        "Hosted checks in a rolling hour": str(quota["perHour"]),
        "Hosted checks in a rolling day": str(quota["perDay"]),
        "Hosted check job, all stages together": f"{verify} minutes",
        "Lean time of a band policy, for each stage": f"{stage} seconds",
        "Lean time of a tree, for all Lean stages together": f"{stage} seconds",
        "Mirror replay, all stages together": f"{mirror} seconds",
        "Memory of one mirror replay stage": f"{int(float(memory))} GiB",
        "Wait for a free Lean slot": f"{slot} seconds",
        "Publication job": f"{publish} minutes",
    }


def table_cells(text, title):
    """Every row of the table with this title, as a list of cells (the bold line `**Table N. title**`)."""
    lines = text.split("\n")
    start = next(i for i, line in enumerate(lines) if re.fullmatch(rf"\*\*Table \d+\. {re.escape(title)}\*\*", line))
    rows = []
    for line in lines[start + 4:]:
        if not line.startswith("|"):
            break
        rows.append([c.strip() for c in re.split(r"(?<!\\)\|", line)[1:-1]])
    return rows


#: The words of every message that a participant can see, as the code builds them: `./forshor` (local, and the status it prints), the pull
#: request comment, and the publication notices. A message is a family: the text after the first words varies.
MESSAGE = re.compile(
    r"(Stopped: (?:memory|time) limit reached\.|Verification could not complete \(not a verdict on your policy\)|Verification stopped \(deterministic\)"
    r"|Rejected: (?:proof check failed|submission not accepted)|Local verification passed\.|Waiting for a maintainer to approve the (?:GitHub Actions )?run"
    r"|Not published: (?:you already submitted this (?:exact )?policy|this (?:exact )?policy is already published)"
    r"|Not started: (?:submission limit reached|the admission check did not finish)|Publication refused|Publication could not complete|Verification out of date"
    r"|Submission accepted and published|Superseded submission|Publication reporting needs recovery|Not run: verification did not pass"
    r"|Verification passed|Verifying|Queued)")
MESSAGE_FILES = ("forshor", "scripts/ci/notify_submitters.js", "scripts/ci/pr_publication.js")
#: The class that the document gives each message. The class is a judgment, so this table is the test's own: it fails when the document
#: and the table differ, and it fails when the code has a message that the table does not list.
MESSAGE_CLASS = {
    "Local verification passed.": "Pass of the local check", "Queued": "Waiting", "Verifying": "Waiting", "Verification passed": "Pass of the proof check",
    "Waiting for a maintainer to approve the run": "Waiting", "Rejected: proof check failed": "Refusal", "Rejected: submission not accepted": "Refusal",
    "Stopped: memory limit reached.": "Limit stop", "Stopped: time limit reached.": "Limit stop",
    "Verification could not complete (not a verdict on your policy)": "Tool stop", "Verification stopped (deterministic)": "Deterministic stop",
    "Not started: submission limit reached": "Quota", "Not started: the admission check did not finish": "Platform fault",
    "Publication refused": "Publisher refusal", "Publication could not complete": "Publication stop", "Verification out of date": "Stale base",
    "Not published: you already submitted this policy": "Repeat of the same account", "Not published: this policy is already published": "Repeat of another account",
    "Rejected: and then the text of a Python error": "Refusal",
    "ForShor: <python> <path>/policy_source.py failed.": "Refusal",
    "Submission accepted and published": "Pass of the publication", "Superseded submission": "Stale result",
    "Publication reporting needs recovery": "Publication stop", "Not run: verification did not pass": "Skipped check",
}
#: The code spells two messages in a second way (the CLI says `this exact policy`). The document must carry both spellings, in the cell of the first.
MESSAGE_ALIAS = {"Waiting for a maintainer to approve the GitHub Actions run": "Waiting for a maintainer to approve the run",
                 "Not published: you already submitted this exact policy": "Not published: you already submitted this policy",
                 "Not published: this exact policy is already published": "Not published: this policy is already published"}


def message_texts(root=REPO):
    found = set()
    for path in MESSAGE_FILES:
        found.update(MESSAGE.findall(_read(root, path)))
    return found


def trust_quotes(root=REPO):
    """The quoted sentences of the legacy trust wording in `harness/LEAN_CHECKS.md`: each must be in the document, word for word."""
    section = _read(root, "evaluation/starter/pack/harness/LEAN_CHECKS.md").split("## Trust Wording")[1].split("\n## ")[0]
    return sorted(set(q for q in re.findall(r'"([^"\n]{15,}?)"', section) if q[0].isupper()))


def numbers(root=REPO):
    """`(label, regex over the document, expected groups)`: a number that a rule states and that the code (or a pack document) holds as a constant."""
    quota = json.loads(_read(root, "scripts/ci/submission-limits.json"))
    workflow = ".github/workflows/table-generation-submission.yml"
    stage = _first(root, workflow, r"POLICY_STAGE_TIMEOUT: [^\n]*?\|\| .(\d+).")
    pack = "evaluation/starter/pack/SUBMISSION_FORMAT.md"
    return [
        ("Policy.lean bytes", r"Keep `Policy\.lean` at ([\d,]+) bytes or less", (f"{int(_number(root, 'scripts/ci/policy_source.py', 'MAX_BYTES')):,}",)),
        ("summary.tex bytes", r"Keep `summary\.tex` at ([\d,]+) bytes or less", (f"{int(_number(root, 'evaluation/summary_tex.py', 'MAX_BYTES')):,}",)),
        ("bands", r"Use from 1 to (\d+) bands", (str(int(_number(root, "evaluation/intake_v2.py", "MAX_POLICY_BANDS"))),)),
        ("k", r"Give each band a `k` from 2 to (\d+)", (str(int(_number(root, "evaluation/intake_v2.py", "MAX_FORSHOR_K"))),)),
        ("openers", r"Use at most (\d+) `@\[` openers", (str(int(_number(root, "scripts/ci/policy_source.py", "MAX_ATTRIBUTE_OPENERS"))),)),
        ("hour and day", r"Start at most (\d+) hosted checks in one rolling hour\. Start at most (\d+) in one rolling day", (str(quota["perHour"]), str(quota["perDay"]))),
        ("active", r"Keep at most (one|\d+) hosted check active", ("one" if quota["active"] == 1 else str(quota["active"]),)),
        ("tree budget", r"share one time budget of (\d+) seconds", (stage,)),
        ("slot wait", r"waits up to (\d+) seconds for a free slot", (str(int(_number(root, "scripts/memcap.py", "SLOT_WAIT_DEFAULT"))),)),
        ("catalytic step width", r"selects the register width `W` from (\d+) to (\d+) qubits", tuple(re.search(r"^W_RANGE = \((\d+), (\d+)\)", _read(root, "evaluation/export_v2/phase_overlay.py"), re.M).groups())),
        ("cma width", r"register width `W` of a `\.cma` leaf from (\d+) to (\d+)", (str(int(_number(root, "evaluation/export_v2/pp_cma.py", "B_MIN"))), re.search(r"^PP_W_RANGE = \(B_MIN, (\d+)\)", _read(root, "evaluation/export_v2/pp_cma.py"), re.M).group(1))),
        ("report stage hours", r"needs ([\d.]+) hours in the report stage", (_first(root, "evaluation/INTAKE_FOR_CI.md", r"takes about ([\d.]+) hours in the report stage"),)),
        ("tree proof seconds", r"A tree of (\d+) nodes needed (\d+) seconds", (_first(root, "evaluation/tree_route/workload.py", r"with (\d+) nodes"), _first(root, "evaluation/tree_route/workload.py", r"took (\d+) s on the hosted runner"))),
        ("tables file", r"Keep a tables file at ([\d,]+) bytes or less", (_first(root, pack, r"One JSON object \(UTF-8, at most ([\d,]+) bytes\)"),)),
        ("tables per file", r"Put at most (\d+) policies in a tables file", (_first(root, pack, r"\(at most (\d+) policies per file\)"),)),
        ("name length", r"Use a policy name of at most (\d+) characters", (_first(root, pack, r"Optional, at most (\d+) characters"),)),
    ]


def table_rows(text, title):
    """`{first cell: second cell}` of the table with this title (the bold line `**Table N. title**`)."""
    lines = text.split("\n")
    start = next(i for i, line in enumerate(lines) if re.fullmatch(rf"\*\*Table \d+\. {re.escape(title)}\*\*", line))
    rows = {}
    for line in lines[start + 4:]:
        if not line.startswith("|"):
            break
        cells = [c.strip() for c in re.split(r"(?<!\\)\|", line)[1:-1]]
        rows[cells[0]] = cells[1]
    return rows


def rust_rules_problems(text, root=REPO):
    """Verify native ForShor-Rust / Submission/policy.json rules and refusal codes are present in AGENT_RULES.md."""
    out = []
    required = (
        ("native submission path", "Submission/policy.json"),
        ("native summary path", "Submission/summary.tex"),
        ("native 2 MiB byte limit", "2,097,152 bytes"),
        ("ForShor-Rust repository", "zapatacomputing/ForShor-Rust"),
        ("ForShor-Rust pin file", "forshor-rust.pin.json"),
        ("ForShor-Rust unknown-field code", "E:parse-unknown-field"),
        ("ForShor-Rust duplicate-key code", "E:parse-duplicate-key"),
        ("ForShor-Rust oversized code", "E:parse-oversized"),
        ("ForShor-Rust private-token code", "E:parse-private-token"),
        ("ForShor-Rust assurance-promotion code", "E:assurance-promotion"),
        ("ForShor-Rust receipt-mismatch code", "E:receipt-mismatch"),
        ("ForShor-Rust emit command", "python starter.py emit"),
        ("ForShor-Rust verify command", "python starter.py verify"),
    )
    for label, needle in required:
        if needle not in text:
            out.append(f"AGENT_RULES.md is missing {label} ({needle!r})")
    return out


def problems(text, root=REPO):
    """Every way in which `text` (the document) does not match the code."""
    out = []
    code, doc = emitted_ids(root), doc_ids(text)
    out += [f"the code can emit R:{i}, and the document does not name it" for i in sorted(code - doc)]
    out += [f"the document names R:{i}, and the code does not emit it" for i in sorted(doc - code)]
    table = table_rows(text, "Limits")
    for label, value in limits(root).items():
        if label not in table:
            out.append(f"the limits table has no row {label!r}")
        elif not table[label].startswith(value):
            out.append(f"the limits table says {table[label]!r} for {label!r}; the code says {value!r}")
    out += number_problems(text, root) + message_problems(text, root) + trust_problems(text, root) + rust_rules_problems(text, root)
    return out


def number_problems(text, root=REPO):
    out = []
    for label, pattern, expected in numbers(root):
        match = re.search(pattern, text)
        if match is None:
            out.append(f"no rule states {label!r} in the form the check reads: {pattern}")
        elif match.groups() != expected:
            out.append(f"the rule on {label!r} says {match.groups()}; the code says {expected}")
    return out


def message_problems(text, root=REPO):
    out = []
    rows = table_cells(text, "Messages")
    by_start = {re.sub(r"`", "", row[0]): row for row in rows}
    found = message_texts(root)
    for message in sorted(found):
        key = MESSAGE_ALIAS.get(message, message)
        if key not in MESSAGE_CLASS:
            out.append(f"the code has the message {message!r}, and the check has no class for it")
        elif not any(key in start for start in by_start):
            out.append(f"the code has the message {message!r}, and the messages table has no row for it")
        elif message != key and not any(message in " ".join(row) for row in rows):
            out.append(f"the messages table does not carry the second spelling {message!r}")
    for message, cls in MESSAGE_CLASS.items():
        row = next((r for start, r in by_start.items() if start.startswith(message)), None)
        if row is None:
            out.append(f"the messages table has no row {message!r}")
        elif not row[2].startswith(cls):
            out.append(f"the messages table says {row[2]!r} for {message!r}; the class is {cls!r}")
    verifier = _read(root, "scripts/policy_verifier.py")
    if 'VERDICT_PREFIX = "Rejected: "' not in verifier or 'unreadable = ("verdict", str(error))' not in verifier:
        out.append("the verifier no longer refuses a declaration or a byte that it cannot read with `Rejected:` and the Python text; check the messages table")
    if "The hosted message starts with `Rejected:`" not in text or "The local message of `./forshor check` starts with `ForShor: <python> <path>/policy_source.py failed.`" not in text:
        out.append("the rule on a file in another encoding must give the hosted form (`Rejected:` and the Python text) and the local form (`ForShor: <python> <path>/policy_source.py failed.`)")
    wrapper = _read(root, "forshor")
    if "failed. {detail}" not in wrapper or "scripts/ci/policy_source.py', root / POLICY" not in wrapper or "print(f'ForShor: {error}'" not in wrapper:
        out.append("`./forshor` no longer shows a local gate failure as `ForShor: <python> <path>/policy_source.py failed.`; check the messages table and the rule on the encoding")
    if len(found) < 15:
        out.append(f"the message search found only {len(found)} messages in the code")
    return out


def trust_problems(text, root=REPO):
    quotes = trust_quotes(root)
    out = [f"the legacy trust wording of harness/LEAN_CHECKS.md is not in the document: {q!r}" for q in quotes if q not in text]
    if len(quotes) < 10:
        out.append(f"the legacy trust wording search found only {len(quotes)} sentences in harness/LEAN_CHECKS.md")
    return out


def main() -> int:
    import sys
    doc_path = REPO / DOC
    errs = problems(doc_path.read_text(encoding="utf-8"), REPO)
    if errs:
        for err in errs:
            print(f"FAIL: {err}", file=sys.stderr)
        return 1
    print(f"agent_rules_check: OK ({DOC}, 0 problems)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

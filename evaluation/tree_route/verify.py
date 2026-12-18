"""Verify one tree submission and write its verification record. Trusted code: it compiles the submitted file with Lean
and never runs anything the submitter wrote.

    python -m tree_route.verify --lean-policy TableGeneration/Submission/Policy.lean --forshor-tree DIR --workdir DIR \\
        --board pp --verification-out verification.json --out result.json          (from evaluation/)

Stages, in order; the first failure ends the run:

  source    `scripts/ci/policy_source.py` (the tree shape rules), before anything is compiled
  kernel    in a disposable copy of the ForShor checkout, the file becomes `Submission/TreePolicyTemplate.lean` and
            `lake build TreePolicySubmission forshor_tree_policy_submission` builds it with the repo-owned
            `TreePolicyCheck.lean` on top: C1-C4 per band, sorted thresholds, `wellFormed`, `#assert_axioms`, and the
            correctness and order-finding certificates at the submission
  document  `lake exe forshor_tree_policy_submission <n>` prints the submission as data, with its Lean-model price at n
  audit     a generated `TreePolicyAudit.lean`: the kernel proves the printed data is the submitted object
  mirror    `mirror.check_raw` re-derives C1-C4, sortedness and well-formedness from the print in Python; it must agree
  board     `board.check`: exact widths, one-qubit negation, the band limit, and the boards' point gate per band
  widths    a generated `TreePolicyWidths.lean`: the kernel proves the width of every call of the tree (`Tree.widthCode`)
  mirror    with `--sto-tree`, the board's evidence for the palette (`bands_evidence`): ForShor's kernel
            (`board_tables`, the widths) for every palette, dyadic or not
  price     `export_v2.tree_overlay`: the board's price on the frozen engine's primitives (evaluated, not proved)
  qubits    on the PhaseProduct board, a generated `TreePolicyQubits.lean`: the kernel proves the ranked Q = 2n + e
  full-qubits a generated `TreePolicyFullQubits.lean`: the kernel proves the full board's Q, the live peak of the
            balanced 2048-bit order-finding circuit through the tree (`TreeReferenceBalancedPeakIs`), the circuit
            `TreePolicySubmission.orderFinding_correct_balanced` certifies
  axioms    every audited declaration of the generated modules uses only the allowed axioms

With `--pp-entry DIR` (a source that names `phaseProductEntry`), stage `pp-input` refuses an entry that is unknown, off the PhaseProduct board
or of another tree (after the document), and the qubits, widths, full-qubits and palette stages take the entry's records when they are exactly
the ones this run would write, at the same ForShor commit (`verify`).

Statuses: `success`; `refused` (a verdict: Lean reported an error in the submitted content, or a rule the verifier owns failed on it); `unverified` (a
limit was reached, memory or time: no verdict on the submission); `tool-failure` (no verdict: a tool or the runner failed, or the stop is deterministic,
that is, two checkers disagree on the same input or a stage cannot finish on it, and running it again gives the same stop). The result's `fault` key
names the class (`verdict`, `limit`, `tool`, `deterministic`) and `check` is `memory` or `timeout` for a limit and `verification` for the other stops.
A command whose Lean errors cannot be attributed to the submission, and any wording this module does not recognise, is a stop, never a verdict:
`classify.py` is the one place that decides.

A PhaseProduct-board success whose bands the policy check accepted (`--sto-tree`, stage mirror) is publishable:
`intake_v2 --publish-from` publishes it on both boards through `tree_route.publish`, where every claim is re-checked.
Its ranked Q is the kernel-checked live peak on the PhaseProduct board (`TreePolicyQubits.qubits`), and on the full board when the
panel prices the plain balanced reference circuit (`TreePolicyFullQubits.fullQubits`); a tree that prices a design is ranked on its
own evaluated Q (`tree_route.publish`).
"""
from __future__ import annotations

import argparse
import datetime
import hashlib
import json
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import summary_tex  # noqa: E402  (the shared rules for the optional summary.tex; evaluation/ is on the path wherever `tree_route` is importable)
from . import ALLOWED_AXIOMS, DOCUMENT_SCHEMA, NAMESPACE, VERIFICATION_SCHEMA
from . import board as boards
from . import classify, guard, lean_modules, mirror, shape

REPO = Path(__file__).resolve().parents[2]
SUBMISSION_DIR = Path("ForShor/ShorVerification/Submission")
TEMPLATE = SUBMISSION_DIR / "TreePolicyTemplate.lean"
AUDIT = SUBMISSION_DIR / "TreePolicyAudit.lean"
QUBITS = SUBMISSION_DIR / "TreePolicyQubits.lean"
WIDTHS = SUBMISSION_DIR / "TreePolicyWidths.lean"
FULL_QUBITS = SUBMISSION_DIR / "TreePolicyFullQubits.lean"
TARGETS = ("TreePolicySubmission", "forshor_tree_policy_submission")
EXE = "forshor_tree_policy_submission"
#: Shared printer; the hybrid, `.shave` driver and banded QFT documents need EXE.
CORE_EXE = EXE + "_core"
#: Lean's own `-M` (its allocator's ceiling). The guard (`tree_route.guard`) adds NO memory cap by default:
#: an optional cap on the whole process group's resident plus swapped pages is switched on with `POLICY_GUARD_CAP_MB` (see `Lake`).
MEMORY_MB = 16384
#: What `TreePolicyCheck.lean` asserts with `#assert_axioms` (its build fails otherwise).
CHECK_OBLIGATIONS = lean_modules.CHECK_OBLIGATIONS
EXIT = {"success": 0, "refused": 1, "tool-failure": 2, "unverified": 3}
DELTAS = (0.01, 3e-4, 1e-4, 1e-6)


#: The note that follows the verifier's sentence in a deterministic stop's check (`scripts/policy_verifier.py` words and places it; a test holds the two equal).
DETERMINISTIC_NOTE = "[deterministic: running the same submission again gives the same result; it is not a verdict on the policy, report it to the maintainers] "


def budget_note(stages: Dict[str, float], peaks: Dict[str, Dict[str, Any]], elapsed: int, timeout: float) -> str:
    """What every non-success detail ends with: where the Lean seconds (and peak memory) went. Module level so that a test can measure the longest one."""
    spent = ", ".join(f"{name} {seconds:g}" for name, seconds in stages.items())
    used = ", ".join(f"{name} {p['peakTotalMiB']}" for name, p in peaks.items() if "peakTotalMiB" in p)
    return (f" (Lean seconds by stage: {spent}; "
            + (f"peak memory MiB by stage (resident + swapped): {used}; " if used else "")
            + f"{elapsed} s elapsed of the {timeout:g} s budget)")


class Stop(Exception):
    """A stage that ended the run. `check` names the check a consumer reports (`policy_verifier._run_tree` falls back to the stage when it is None);
    only a limit carries `memory` or `timeout`, and a tool failure is the `verification` check, as in the band route, so that no consumer posts it as
    a rejection of the policy. `deterministic` marks a stop no retry can change. `fault` is the class the participant reads (`classify`)."""

    def __init__(self, status: str, stage: str, detail: str, check: Optional[str] = None, deterministic: bool = False):
        super().__init__(f"{status} at {stage}: {detail}")
        self.status, self.stage, self.detail, self.deterministic = status, stage, detail, deterministic
        self.check = check or ("verification" if status == "tool-failure" else None)
        if status == "unverified" and self.check not in ("memory", "timeout"):
            raise ValueError("an `unverified` stop is a limit and names `memory` or `timeout`")
        if status == "refused":
            self.fault = classify.VERDICT
        elif self.check in ("memory", "timeout"):
            self.fault = classify.LIMIT
        else:
            self.fault = classify.DETERMINISTIC if deterministic else classify.TOOL


def canonical(value) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def digest_of(raw: dict) -> str:
    """The tree submission's identity: the printed bands, options and tree, canonically."""
    return sha256_bytes(canonical({"route": "tree", "raw": raw}))


class Lake:
    """`lake` in a prepared ForShor checkout. A test replaces it with a fake that answers the same three calls."""

    def __init__(self, tree: Path, timeout: float, cap_mb: Optional[int] = None, core: bool = False):
        # cap_mb: the group's memory cap in MiB; None (the default) reads POLICY_GUARD_CAP_MB, and unset there means NO cap
        self.tree, self.deadline = Path(tree), time.monotonic() + timeout
        self.cap_mb = guard.cap_mb_from_env() if cap_mb is None else cap_mb
        # `scripts/tree_copy.py:core_exe_for` selects the initial executable.
        self.targets = ("TreePolicySubmission", CORE_EXE) if core else TARGETS
        self.exe_name = CORE_EXE if core else EXE

    def remaining(self) -> float:
        return max(5.0, self.deadline - time.monotonic())

    def _run(self, args: List[str], log: Path) -> Dict[str, Any]:
        record = {"args": args, **guard.run(args, cwd=self.tree, timeout=self.remaining(),
                                            cap_bytes=None if self.cap_mb is None else self.cap_mb << 20)}
        log.write_text(json.dumps(record, indent=1), encoding="utf-8")
        return record

    def build(self, log: Path) -> Dict[str, Any]:
        return self._run(["lake", "build", *self.targets], log)

    def exe(self, args: List[str], log: Path) -> Dict[str, Any]:
        record = self._run(["lake", "exe", self.exe_name, *args], log)
        if self.exe_name != EXE:
            sys.path.insert(0, str(REPO / "scripts"))
            from tree_copy import misrouted
            if misrouted(record["returncode"], record["stderr"]):
                # The core requested the full printer. Retry only once.
                built = self._run(["lake", "build", EXE], log)
                if built["returncode"] == 0:
                    self.targets, self.exe_name = TARGETS, EXE
                    record = self._run(["lake", "exe", EXE, *args], log)
                else:
                    record = built
        return record

    def lean(self, module: Path, log: Path) -> Dict[str, Any]:
        return self._run(["lake", "env", "lean", "-M", str(MEMORY_MB), "--json", str(module)], log)


#: The per-stage measurements `Lake` returns from the guard and the record keeps under `telemetry` (integers: MiB and a count).
PEAK_KEYS = ("peakRssMiB", "peakSwapMiB", "peakTotalMiB", "peakProcesses")


def _stop_from(outcome: classify.Outcome, stage: str, doing: str, sentence: str = "") -> Stop:
    """The stop for a failed command. `doing` completes a sentence ("while checking the submission"); `sentence` introduces the Lean error of a verdict
    or of a stop on a module the platform generated."""
    quote = f" (Lean reported: {outcome.quote})" if outcome.quote else ""
    if outcome.fault == classify.LIMIT:
        return Stop("unverified", stage, f"{outcome.what} reached {doing}{quote}", check=outcome.kind)
    if outcome.fault == classify.VERDICT:
        return Stop("refused", "axioms" if stage == "kernel" and "axiom" in outcome.error else stage, sentence + outcome.error)
    detail = sentence + outcome.error if outcome.error else f"{outcome.what} {doing}{quote}"
    return Stop("tool-failure", stage, detail, deterministic=outcome.fault == classify.DETERMINISTIC)


def _shave_ledger_refusal(record: Dict[str, Any]) -> Optional[str]:
    """Only the full tree printer's two budget diagnostics are verdicts, never a failed retry build."""
    if record["returncode"] != 3 or record.get("args", [])[:3] != ["lake", "exe", EXE]:
        return None
    from export_v2.shave_aqft_driver import BUDGET_REFUSAL
    from export_v2.shave_provider import CUT_LEDGER_REFUSAL
    # Match the entire Lean diagnostic. Only the ledger numerals vary.
    for template in (BUDGET_REFUSAL, CUT_LEDGER_REFUSAL):
        pattern = re.escape(template)
        for field in ("{floor}", "{rounds}", "{num}", "{den}"):
            pattern = pattern.replace(re.escape(field), "[0-9]+")
        for line in record["stderr"].splitlines():
            if re.fullmatch(pattern, line):
                return line
    return None


def _judged(record: Dict[str, Any], stage: str, doing: str, *, source: str, files, sentence: str = "", failure: str = classify.VERDICT) -> None:
    """Raise the `Stop` that a failed command is, or return when it passed."""
    outcome = classify.judge(record, source=source, files=files, failure=failure, memory_mb=MEMORY_MB)
    if outcome is not None:
        if source == "exe" and stage == "document" and outcome.fault == classify.DETERMINISTIC:
            refusal = _shave_ledger_refusal(record)
            if refusal is not None:
                raise Stop("refused", stage, refusal)
        raise _stop_from(outcome, stage, doing, sentence)


def _described(error: BaseException) -> str:
    """The exception's type and message, never its traceback: the message can carry the submission's own bytes, so it is bounded."""
    return f"{type(error).__name__}: {str(error)[:300]}"


def _python_stop(stage: str, error: Exception, again) -> Stop:
    """The stop for an exception raised by this verifier's own Python code while it handled the submission's data. It is never a verdict on the policy.
    An exhausted Python process is a memory limit; a fault of the machine (a full disk, a missing module, a failed child process) is a tool failure that
    a re-run may clear; anything else is the same exception on the same bytes, which `again` (the same call once more) establishes: if the second call
    raises the same exception, the stop is deterministic (running the submission again gives it again), else it is a tool failure."""
    if isinstance(error, MemoryError):
        return Stop("unverified", stage, f"memory limit (the verifier's own Python process ran out of memory) reached in stage {stage}", check="memory")
    if isinstance(error, (OSError, ImportError, subprocess.SubprocessError)):
        return Stop("tool-failure", stage, _described(error))
    if isinstance(error, RecursionError):                       # the same bytes recurse the same way
        return Stop("tool-failure", stage, _described(error), deterministic=True)
    try:
        again()
    except Exception as second:                                 # noqa: BLE001
        same = type(second) is type(error) and str(second) == str(error)
    else:
        same = False
    return Stop("tool-failure", stage, _described(error), deterministic=same)


def _py(stage: str, function, *args, expected: tuple = (), **kwargs):
    """Call `function` (this verifier's own Python on the submission's data). A `Stop` and the exceptions in `expected` pass through unchanged; any other
    exception becomes the `Stop` that `_python_stop` decides."""
    try:
        return function(*args, **kwargs)
    except Stop:
        raise
    except expected:
        raise
    except Exception as error:                                  # noqa: BLE001
        raise _python_stop(stage, error, lambda: function(*args, **kwargs)) from None


def _limit_stop(limit: Tuple[str, str], stage: str, doing: str) -> "Stop":
    kind, sentence = limit
    return Stop("unverified", stage, f"{sentence} reached {doing}", check=kind)


def _messages(stdout: str) -> List[dict]:
    out = []
    for line in stdout.splitlines():
        line = line.strip()
        if line.startswith("{"):
            try:
                out.append(json.loads(line))
            except ValueError:
                pass
    return out


_AXIOMS = re.compile(r"'([^']+)' depends on axioms: \[([^\]]*)\]")
_NO_AXIOMS = re.compile(r"'([^']+)' does not depend on any axioms")


def axiom_report(record: Dict[str, Any]) -> Dict[str, List[str]]:
    """`#print axioms` output of a compiled module: declaration -> axioms."""
    report: Dict[str, List[str]] = {}
    texts = [str(m.get("data", "")) for m in _messages(record["stdout"])] + [record["stdout"]]
    for text in texts:
        for name, axioms in _AXIOMS.findall(text):
            report[name] = sorted(a.strip() for a in axioms.split(",") if a.strip())
        for name in _NO_AXIOMS.findall(text):
            report[name] = []
    return report


def check_axioms(report: Dict[str, List[str]], required) -> List[str]:
    problems = [f"{name}: no axiom report" for name in required if name not in report]
    problems += [f"{name} depends on {sorted(set(axioms) - set(ALLOWED_AXIOMS))}" for name, axioms in report.items()
                 if set(axioms) - set(ALLOWED_AXIOMS)]
    return problems


def _source_gate(source: str) -> None:
    sys.path.insert(0, str(REPO))
    from scripts.ci import policy_source
    if not policy_source.is_tree_source(source):
        raise Stop("refused", "source", f"not a tree submission: it does not open `namespace {NAMESPACE}`")
    try:
        policy_source.validate(source)
    except ValueError as error:
        raise Stop("refused", "source", str(error)) from None


def checkout_commit(forshor_tree: Optional[Path]) -> Optional[str]:
    """The commit of a clean ForShor checkout, or None (no checkout, not a git checkout, or local edits)."""
    if not forshor_tree:
        return None
    try:
        head = subprocess.run(["git", "-C", str(forshor_tree), "rev-parse", "HEAD"], capture_output=True, text=True,
                              check=True).stdout.strip()
        dirty = subprocess.run(["git", "-C", str(forshor_tree), "status", "--porcelain", "--untracked-files=no"],
                               capture_output=True, text=True, check=True).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return None
    return None if dirty else head


def _pp_bundle(source: str, pp_entry_dir: Optional[Path]) -> Optional[Dict[str, Any]]:
    """The PhaseProduct entry the source names (`phaseProductEntry`) and its archived files (`export_v2.pp_input.load`), or None. Called after the
    source gate, which refuses a malformed declaration."""
    if pp_entry_dir is None:
        return None
    sys.path.insert(0, str(REPO))
    from scripts.ci import policy_source
    from export_v2 import pp_input
    try:
        return pp_input.load(pp_entry_dir, policy_source.declared_pp_entry(source))
    except pp_input.PPInputRefused as refusal:
        raise Stop("refused", "pp-input", refusal.reason) from None
    except pp_input.PPInputUnavailable as error:
        raise Stop("tool-failure", "pp-input", str(error)) from None


def _check_pp_parent(bundle: Dict[str, Any], *, digest: str, mode: str, raw: dict, source: str) -> None:
    """The entry is on the PhaseProduct board and holds this very policy, priced alike on the PhaseProduct row (`pp_input.check_parent`), and its
    archived verification is a tree's whose printed raw is this run's. Raises `PPInputRefused`."""
    import intake_v2
    from export_v2 import pp_input
    try:
        kind = intake_v2.pp_row_kind(source)
    except intake_v2.Refused as refusal:
        raise pp_input.PPInputRefused(refusal.reason) from None
    pp_input.check_parent(bundle, digest=digest, mode=mode, route="tree", kind=kind)
    v = bundle.get("verification")
    printed = v.get("printed") if isinstance(v, dict) else None
    if not isinstance(v, dict) or v.get("route") != "tree" or not isinstance(printed, dict) or printed.get("raw") != raw:
        raise pp_input.PPInputRefused(f"phaseProductEntry names {bundle['id'][:12]}, whose archived verification is not a tree printing this "
                                      "submission's bands, tables and tree; an order-finding submission keeps them exactly (R:pp-input-policy)")


def _pp_commit(bundle: Dict[str, Any]) -> Optional[str]:
    """The ForShor commit the entry's kernel ran at, as its palette envelope records it (`point_rule.tree_kernel_block`, the `checkout_commit` of
    its run), or None when the entry records none."""
    try:
        commit = bundle["verification"]["envelope"]["record"]["kernel"]["forshorCommit"]
    except (KeyError, TypeError):
        return None
    return commit if isinstance(commit, str) and re.fullmatch(r"[0-9a-f]{40}", commit) else None


def _reusable_proof(bundle: Dict[str, Any], key: str, expected: Dict[str, Any], obligations) -> Optional[Dict[str, List[str]]]:
    """The entry's axiom report for `obligations` when its proof record `key` is exactly `expected` (the record, module text included, this run
    would write), else None: the run then proves the module itself. The caller has established the entry ran at this run's ForShor commit."""
    v = bundle.get("verification")
    if not isinstance(v, dict) or v.get("status") != "success" or v.get(key) != expected:
        return None
    axioms = v.get("axioms")
    if not isinstance(axioms, dict):
        return None
    taken = {name: axioms.get(name) for name in obligations}
    if not all(isinstance(a, list) and all(isinstance(x, str) for x in a) for a in taken.values()):
        return None
    return {name: list(a) for name, a in taken.items()}


def _reusable_palette(bundle: Dict[str, Any], policy_json: Dict[str, Any], document: Dict[str, Any], widths_sha256: str,
                      forshor_commit: str) -> Optional[Dict[str, Any]]:
    """The entry's palette envelope when the policy check accepts it for this policy (`pp_input.reusable_envelope`) and its kernel record is the
    one this run's gate would write (this document's `board_tables`, this run's ForShor commit and widths module), else None. A reuse is only
    ever skipped work: any fault deciding it leaves the gate to run."""
    from export_v2 import epoch, point_rule, pp_input
    try:
        envelope = pp_input.reusable_envelope(bundle, policy_json, epoch.model_of(), "pp")
        if envelope is None:
            return None
        kernel = point_rule.tree_kernel_block(document.get("board_tables"), forshor_commit, widths_sha256, point_rule.policy_rule(policy_json))
        return json.loads(json.dumps(envelope)) if envelope["record"]["kernel"] == kernel else None
    except Exception:                                           # noqa: BLE001
        return None


def _pin_stop(commit: Optional[str], pin: str) -> Stop:
    """The ForShor checkout this run used is not the one a tree's palette is admitted at: the runner's setup is inconsistent, whatever the policy says, so it is
    a deterministic stop of the verification (the same checkout gives the same stop), never a rejection of the submission."""
    return Stop("tool-failure", "setup", f"the ForShor checkout of this run is at {str(commit)[:9]} (or has local edits), not at the pinned verifier "
                                          f"{pin[:9]} that a tree's palette is admitted at: the platform's setup is inconsistent", deterministic=True)


def _prepare(forshor_tree: Path, workdir: Path, source: bytes) -> Path:
    sys.path.insert(0, str(REPO / "scripts"))
    from tree_copy import copy_lean_tree
    tree = workdir / "forshor-tree"
    if tree.exists():
        shutil.rmtree(tree)
    copy_lean_tree(forshor_tree, tree)
    target = tree / TEMPLATE
    if not (target.parent / "TreePolicyCheck.lean").is_file():
        raise Stop("tool-failure", "setup", "the ForShor checkout has no tree submission files (it needs ForShor's "
                                            "TreePolicyCheck.lean, TreePolicyMain.lean and lean_lib TreePolicySubmission)")
    target.unlink(missing_ok=True)
    target.write_bytes(source)
    for generated in (AUDIT, QUBITS, WIDTHS):
        (tree / generated).unlink(missing_ok=True)
    return tree


#: A tree's ancilla-free document (`submittedOverflow := .shave`, ForShor `TreePolicyMainShared`: `forshor.shave-tree/v1`).
SHAVE_TREE_SCHEMA = "forshor.shave-tree/v1"


def _no_repeated_keys(pairs):
    keys = [k for k, _ in pairs]
    if len(keys) != len(set(keys)):
        raise ValueError(f"a repeated key {sorted({k for k in keys if keys.count(k) > 1})}")
    return dict(pairs)


def _document(record: Dict[str, Any]) -> dict:
    shaved = [line for line in record["stdout"].splitlines()
              if line.startswith("{") and f'"schema":"{SHAVE_TREE_SCHEMA}"' in line]
    if record["returncode"] == 0 and shaved:
        # shave: the tree's ancilla-free document (printed compressed, keys sorted): its IR, the tree record (`raw`) and
        # `bands` (DL10 and later), and the full board (`full_board`); priced by `_shave_tree`
        try:
            # D4tree FROM_D4TREE_NEGATION: the wire is decoded strictly (a repeated key, e.g. two `scratch_negation`, has no
            # single reading; Lean's `Json.compress` never prints one)
            parsed = json.loads(shaved[0], object_pairs_hook=_no_repeated_keys)
        except ValueError as error:
            raise Stop("tool-failure", "document", f"the tree's ancilla-free document does not decode strictly: {error}",
                       deterministic=True) from None
        if not isinstance(parsed.get("raw"), dict):
            raise Stop("tool-failure", "document", "R:shave-tree-record: the tree's ancilla-free document prints no tree "
                       "record (raw: bands and tree), so this route cannot bind its circuit to the submission",
                       deterministic=True)
        return parsed
    lines = [line for line in record["stdout"].splitlines() if line.startswith('{"schema"')]
    if record["returncode"] != 0 or len(lines) != 1:
        raise Stop("tool-failure", "document", "nothing was printed: " + (record["stderr"] or record["stdout"])[-1200:], deterministic=True)
    try:
        return lean_modules.validate_document(json.loads(lines[0]))
    except (ValueError, mirror.BadDocument) as error:
        raise Stop("tool-failure", "document", f"printed document rejected: {error}", deterministic=True) from None


def _shave_tree(document: Dict[str, Any], board: str, leaf=None) -> Dict[str, Any]:
    """A tree's ancilla-free document bound to its record and priced (`intake_v2.shave_tree_document`, then `pricing` with
    the `ShavedTreeProvider`): the agreement record and, per delta, the board's Q, T and the label it carries. Raises Stop."""
    return shave_tree_priced(document, board, leaf)[1]


def shave_tree_priced(document: Dict[str, Any], board: str, leaf=None) -> tuple:
    """`(provider, record)` of `_shave_tree`: the bound `ShavedTreeProvider` beside the record (publication prices with it,
    `publish.check_shave_record`). Raises Stop."""
    import intake_v2
    from export_v2 import pricing
    checked = mirror.check_raw(document["raw"])
    if not checked["admissible"]:
        raise Stop("refused", "mirror", "the tree record is not an admissible tree")
    try:
        provider = intake_v2.shave_tree_document(document, document["raw"])
        hooks = {"measured": True} if board == "full" and _shave_readout(document) == "semiclassical" else {}
        if board == "full" and provider.comparator == "hybrid":
            hooks["hybrid"] = True
        if leaf is not None and leaf.get("form") == "signed_product":       # upstream #101
            from export_v2 import signed_product_leaf
            hooks["leaf"] = signed_product_leaf.SignedProductLeaf()
        elif leaf is not None and leaf.get("form") in ("uniform", "cma"):
            # K4 on the tree (`TreeCell.attestKick`): the kick-form leaf as the document prints it (a cma leaf's ceiling,
            # cutoff and rest; uniform is the catalyticB2 selector)
            from export_v2 import phase_leaf
            hooks["leaf"] = phase_leaf.parse_leaf(document) or phase_leaf.Leaf("uniform")
        elif leaf is not None:
            from export_v2 import phase_leaf
            hooks["leaf"] = phase_leaf.Leaf(leaf["form"], method=leaf.get("method"))
        hooks.update(_tree_kick_options(document, board, leaf))
        prices = {}
        # an ancilla-free row exists at delta 1e-2 only (`shave_provider.SHAVE_DELTA`, COMPAT A7), the hybrid's included
        from export_v2 import mapping, shave_provider
        for key in (shave_provider.SHAVE_DELTA,):
            view = pricing.price_views(provider, "tree (shave)", key, [board], **hooks)[board]
            panel = provider.panel(view, board=board, epoch="e", row_id="0" * 40, delta=key, verification={})
            ranked = mapping.ranked_price_of(panel["fullRun"]) if board == "full" else mapping.standalone_price_of(panel)
            prices[key] = {"qubits": ranked["qubits"], "T": ranked["T"], "proofs": view["shave"]["proofs"],
                           "tStrict": view["shave"]["tStrict"], "tStrictRule": view["shave"]["tStrictRule"],
                           "qubitsStrict": view["shave"]["qubitsStrict"],
                           "synthesis": view["shave"]["synthesis"], "qubitsStatus": view["shave"]["qubitsStatus"],
                           **({"exponent": view["shave"]["exponent"]} if board == "full" else {})}
    except intake_v2.Refused as refusal:
        # the printed document disagrees with the price, or names no record: this verifier's fault, never a verdict
        raise Stop("tool-failure", "shave", str(refusal), deterministic=True) from None
    except ValueError as error:
        # an option the board does not offer beside the ancilla-free tree (`R:shave-*`): a refusal, as `boards.check`'s
        raise Stop("refused", "board", str(error)) from None
    return provider, {"irAgreement": view["shave"]["irAgreement"], "prices": prices, "mirror": checked}


def _tree_kick_options(document: Dict[str, Any], board: str, leaf=None) -> Dict[str, Any]:
    """The kick declarations a tree's `.shave` document prints beside its leaf (K4 on the tree, `TreeCell.attestKick`):
    the primitive (catalyticB2 on either board, as `primitive` / `full_primitive`; adaptiveB3 on the PhaseProduct board,
    the full run plain as Lean's `KScopes.ofDecl`), and on the full board the design's catalytic QFT families and phase
    steps, or a quotient-stream profile (lane Q's kick labels on the tree board). A primitive printed as the uniform leaf
    is the leaf's. Raises ValueError (`R:shave-*`)."""
    from export_v2 import full_board_primitive as fbp, full_run_design as frd
    out: Dict[str, Any] = {}
    selection = document.get(fbp.PRIMITIVE_KEY)
    backend = selection.get("backend") if isinstance(selection, dict) else None
    if backend is not None and not (leaf is not None and leaf.get("form") == "uniform"):
        if board == "full":
            if backend == "catalytic-b2":
                out["full_primitive"] = selection
        else:
            out["primitive"] = selection
    full_run = document.get(frd.KEY)
    if board == "full" and full_run is not None:
        # only a kick-form or quotient-stream design is passed: the tree's other designs (synthesis methods, Ross-Selinger
        # bands) keep the route they had, through the printed document's agreement
        from export_v2 import fallback_overlay, request as _request, shave_kick_scoped as sks
        cut_kick = document.get("shave_kick_full_board") and (document.get("full_board") or {}).get("cut_ledger")
        if cut_kick:
            from export_v2 import shave_cut_design
            design, methods = shave_cut_design.selection(document)
        else:
            stripped, methods = fallback_overlay.split_rotations(full_run)
            design = _request._shave_design_of(stripped) if stripped is not None else None
        from export_v2 import shave_provider as _sp
        if isinstance(design, dict) and set(design) == {"quotient"}:
            out["design"] = design
        elif cut_kick or sks.kick_design_of(design)[0]:
            out["design"] = design
            if methods:
                out["fallback"] = methods
        else:
            # PREAUDIT M2 (T-11, T-13): a synthesis-only design and approximate Ross-Selinger families are the tree's too
            # (Lean prints both; derived): passed as the policy route passes them (`fallback`, `design`)
            if design and _sp.reference_design(design):
                out["design"] = design
            if methods:
                out["fallback"] = methods
    fb_ = document.get("full_board") if isinstance(document.get("full_board"), dict) else {}
    on_hybrid = fb_.get("submitted_comparator") == "HRS-PP-hybrid" or document.get("submitted_comparator") == "HRS-PP-hybrid"
    if board == "full" and document.get("submitted_aqft_driver") is not None and not on_hybrid:
        # (beside the hybrid the driver is its cuts, merged into the cut record: bound by `bind_shave_hybrid_options`)
        # B20 (M1 group 2): the tree's J5 with the approximate-QFT driver (`treeShaveDriverDoc`), held to its `aqft_driver`
        # record at pricing as on the policy board. The driver's names and stacking (`R:aqft-stacked`) are checked here;
        # `.grow`'s composition gate (`intake_v2.check_driver_composed`: catalyticB2 beside a driver and a QFT design) is not
        # this route's: `.shave` prices those compositions itself (the mixed run, banded: D2tree's treeband cell)
        import intake_v2
        from export_v2 import steps_compose
        try:
            driver = steps_compose.compiled_aqft(document)
        except intake_v2.Refused as error:
            raise ValueError(error.reason) from error
        out["aqft"] = None if driver is None else json.loads(json.dumps(driver))
    return out


def shave_palette_binding(document: Dict[str, Any]) -> str:
    """The sha-256 a shave tree's palette kernel block carries in its widths slot (`point_rule.tree_kernel_block`): a shave
    tree builds no widths module, so the slot binds the printed document's circuit, its `shave_ir` (canonical JSON)."""
    return hashlib.sha256(json.dumps(document.get("shave_ir"), sort_keys=True, separators=(",", ":")).encode("utf-8")).hexdigest()


def _shave_readout(document: Dict[str, Any]) -> str:
    fb = document.get("full_board") or {}
    return ("semiclassical" if fb.get("entry") in ("shave_readout_round", "shave_hybrid_round", "shave_quotient_readout_round")
            else "coherent")


def bands_evidence(policy_json: Dict[str, Any], *, sto_tree: Optional[Path], workdir: Path, mirror_fn=None,
                   document: Optional[Dict[str, Any]] = None, widths_sha256: Optional[str] = None,
                   forshor_commit: Optional[str] = None) -> Optional[Dict[str, Any]]:
    """The board's evidence for the tree's palette: the envelope every submission row's `verification.stoMirror` is read
    from. This is the one place the tree route asks for it.

    Every palette, dyadic or not, is ForShor's kernel's: `board_tables` in the submission's build and the tree's widths
    module (`point_rule.tree_kernel_block`, `evidence.tree_general_envelope`), with the Python cross-check beside it. A
    tree is never held to STO's band-ladder threshold rule, which has no role for a tree. None when no STO checkout was
    given (a local check; such a record is not publishable). `mirror_fn` replaces it (a test seam)."""
    from export_v2 import point_rule
    if mirror_fn is None and sto_tree is None:
        return None
    out = Path(workdir) / "evidence"
    if mirror_fn is not None:
        return mirror_fn(policy_json, "pp", Path(sto_tree) if sto_tree else None, out, fast=True)
    from export_v2.evidence import tree_general_envelope
    from export_v2.readout_overlay import VERIFIER_PIN
    if forshor_commit != VERIFIER_PIN:
        raise _pin_stop(forshor_commit, VERIFIER_PIN)
    try:
        rule = point_rule.policy_rule(policy_json)
    except point_rule.PointRuleError as error:                  # a point the palette itself cannot be read from: the submission's
        raise Stop("refused", "points", str(error)) from None
    try:
        kernel = point_rule.tree_kernel_block((document or {}).get("board_tables"), forshor_commit, widths_sha256, rule,
                                              shave=(document or {}).get("schema") == SHAVE_TREE_SCHEMA)
    except point_rule.PointRuleError as error:                  # the kernel's printed fields disagree with what the verifier computes: the platform's
        raise Stop("tool-failure", "points", str(error), deterministic=True) from None
    return tree_general_envelope(policy_json, Path(sto_tree), out, kernel)


def _palette_gate(policy_json: Dict[str, Any], *, sto_tree: Optional[Path], workdir: Path, mirror_fn, document: Dict[str, Any],
                  widths_sha256: str, forshor_commit: Optional[str]) -> Optional[Dict[str, Any]]:
    """The board's evidence for the palette (`bands_evidence`) and the policy check's verdict on it (`stomirror_from_envelope`): the envelope,
    or None when there is no STO checkout; a `Stop` when the board or the policy check refuses. Python only: it needs the printed document, the
    policy and the sha-256 of the widths module's text, not the widths proof. Run twice per verification, an early dry run into another
    directory and the real call (see `verify`)."""
    envelope = bands_evidence(policy_json, sto_tree=sto_tree, workdir=workdir, mirror_fn=mirror_fn, document=document,
                              widths_sha256=widths_sha256, forshor_commit=forshor_commit)
    if envelope is not None:
        from export_v2 import epoch
        from export_v2.evidence import stomirror_from_envelope
        accepted, why = stomirror_from_envelope(envelope, policy_json, epoch.model_of(), "pp")
        if accepted is None:
            raise Stop("refused", "mirror", f"the policy check does not accept the bands: {why}")
    return envelope


_LIMIT_TEXT = re.compile(r"\b(?:time limit|memory limit \(\d+ MB\)) reached")


def _stop_detail(stop: Stop, record: Dict[str, Any]) -> str:
    """A stop's detail for the participant, without the verifier's own sentence (`policy_verifier.stop_detail` puts that first): a tool or deterministic stop
    names its stage; a limit stop that follows the workload estimate adds the estimate (why this tree ran out: the budget is shared and the work grows
    with the tree)."""
    detail = stop.detail
    if stop.fault in (classify.TOOL, classify.DETERMINISTIC) and stop.stage != "verification":
        detail = f"stage {stop.stage}: {detail}"
    if record.get("workload") and stop.stage in ("full-qubits", "preflight") and (stop.check in ("timeout", "memory") or _LIMIT_TEXT.search(stop.detail)):
        from . import workload
        detail += ". " + workload.sentence(record["workload"])
    return detail


def selection_record(raw: dict, document: dict, source: str, *, provider=None) -> Dict[str, Any]:
    """The readout route's verification of the printed document's selections (the readout, the full-run design, the
    synthesis methods, the driver, the HRS-PP-hybrid, the full-board primitive), through the functions a band policy's
    verification runs (`intake_v2.gate_readout_selections`, `bind_readout_route`, `qualification_record`) with the tree's
    PhaseProduct provider in the policy's place. Returns the receipt's `local*Qualification` keys (none for a plain coherent tree, which
    names no selection)."""
    import intake_v2
    from export_v2 import engine, epoch, pp_provider
    selectors = [k for k in lean_modules.SELECTION_KEYS if k not in ("submitted_readout", "board_tables")]
    try:
        # A leaf (or the full-board primitive the uniform leaf is) that the SOURCE declares is bound whether or not the
        # document prints it, as on the band route: a declaration the print lacks is refused, never priced as plain.
        declared = intake_v2.leaf_declared(source) is not None or bool(intake_v2.full_board_primitive_declared(source))
    except intake_v2.Refused as refusal:
        raise Stop("refused", refusal.stage, refusal.reason) from None
    if document.get("submitted_readout") != "semiclassical" and not any(k in document for k in selectors) \
            and not declared:
        return {}                                   # the plain coherent tree: no selection to qualify
    pp = provider if provider is not None else pp_provider.TreeProvider(raw)
    view = pp.export_view(document)
    try:
        intake_v2.refuse_awaiting_proofs(pp, document)
        if provider is None:
            intake_v2.gate_readout_selections(source, view)
        P = engine.load().tables.Policy.from_json(policy_json_of_raw(raw))
        selected, readout, full_primitive, comparator = intake_v2.bind_readout_route(P, document, source, epoch.model_of(),
                                                                                    provider=pp)
        return intake_v2.qualification_record(pp, view, selected, readout, full_primitive, comparator)
    except intake_v2.Refused as refusal:
        raise Stop("refused", refusal.stage, refusal.reason) from None
    except intake_v2.Incomplete as stop:
        text = str(stop).removesuffix(" This is not a verdict on the policy.")
        if stop.stage in ("memory", "timeout"):
            raise Stop("unverified", "selection", text, check=stop.stage) from None
        # a checker that disagrees with ForShor's kernel, or an engine at another epoch than the run expects, gives the same stop every time
        raise Stop("tool-failure", "selection", text, deterministic=stop.stage in ("unverified", "epoch")) from None


def policy_json_of_raw(raw: dict) -> Dict[str, Any]:
    from .publish import policy_json_of
    return policy_json_of(raw)


def verify(source_bytes: bytes, *, forshor_tree: Optional[Path], workdir: Path, board: str = "pp",
           timeout: float = 7200.0, lake: Optional[Lake] = None, pricer=None, sto_tree: Optional[Path] = None,
           mirror_fn=None, full_extras=None, full_roots=None, summary: Optional[str] = None,
           pp_entry_dir: Optional[Path] = None) -> Dict[str, Any]:
    """Run every stage on the submitted bytes. Never raises for a bad submission. `summary` is the text of the optional summary.tex that goes with the
    policy: held to the shared rules before any Lean runs, then carried in the record as data (the three keys the publisher compares with the file at the
    head commit; it never changes the digest or the verdict). `lake`, `pricer`, `mirror_fn`,
    `full_extras` and `full_roots` are test seams (`pricer(raw, board_rules, deltas)` defaults to the overlay, `mirror_fn` to the policy
    check's harness on `sto_tree`, `full_extras(raw)` to `tree_overlay.full_peak_extras`, `full_roots(raw)` to
    `tree_overlay.full_peak_roots`).

    `pp_entry_dir` is the bundle of the PhaseProduct entry the source names (`phaseProductEntry`, `export_v2.pp_input`). The entry must hold this
    very tree (stage `pp-input`, R:pp-input-*). Its proofs of the PhaseProduct board's Q, the widths and the full board's Q, and its palette
    envelope, are taken instead of run again, each only when it is exactly the record this run would write (the module's text) and the entry's
    kernel ran at this run's ForShor commit; the record's `ppEntry` names the entry and what was taken. The kernel, document, audit, mirror, board,
    price and selection stages and the axiom check always run."""
    workdir = Path(workdir).resolve()
    workdir.mkdir(parents=True, exist_ok=True)
    started = time.monotonic()
    record: Dict[str, Any] = {
        "schema": VERIFICATION_SCHEMA, "route": "tree", "board": board, "leanSha256": sha256_bytes(source_bytes),
        "createdAt": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds"),
        "publishable": False}
    stages: Dict[str, float] = {}
    peaks: Dict[str, Dict[str, int]] = {}       # what each Lean stage used (the guard's samples): data for the runner and cap decisions, never a gate
    bundle: Optional[Dict[str, Any]] = None     # the PhaseProduct entry this submission takes (`pp_entry_dir`)
    reused: List[str] = []                      # the stages whose result was taken from it
    commit: Optional[str] = None                # this run's ForShor commit, read once when there is an entry

    def took(stage: str, ran: Dict[str, Any]) -> None:
        stages[stage] = ran["seconds"]
        peaks[stage] = {k: ran[k] for k in PEAK_KEYS if k in ran}

    def taken(stage: str) -> None:
        if stage != "palette":                  # a Lean stage that did not run: no seconds, no peaks
            stages[stage] = 0.0
        reused.append(stage)

    def finish(status: str, stage: str, detail: str, **extra) -> Dict[str, Any]:
        if bundle is not None:
            from export_v2 import pp_input
            record[pp_input.RECEIPT_KEY] = pp_input.receipt(bundle, reused)
        if status != "success" and stages:
            # Every Lean stage draws on ONE budget (`timeout`, POLICY_STAGE_TIMEOUT in CI), so a submitter whose run stopped on a
            # limit needs to see where the seconds went.
            detail = detail + budget_note(stages, peaks, round(time.monotonic() - started), timeout)
        out = {**record, "status": status, "phase": stage, "detail": detail, **extra,
               "stages": stages, "telemetry": {"capMiB": getattr(lake, "cap_mb", None), "leanMemoryMiB": MEMORY_MB, "stages": peaks},   # capMiB null: no guard cap
               "seconds": round(time.monotonic() - started, 1)}
        return out

    try:
        if summary is not None:
            data = summary.encode("utf-8", "surrogatepass")
            if (why := summary_tex.problem(data)):
                raise Stop("refused", "summary", why)
            record.update(summarySource=summary, summarySha256=summary_tex.sha256(data), summaryBytes=len(data))
        try:
            source = source_bytes.decode("utf-8")
        except UnicodeDecodeError as error:
            raise Stop("refused", "source", f"Policy.lean is not UTF-8: {error}") from None
        _py("source", _source_gate, source)
        record["leanSource"] = source
        # freeing:D3 begin
        # The bit-sliced adder (`def slicedAdd : Bool := true`): inert in Lean, read from the verified source alone and bound to it
        # by hash, as `intake_v2.sliced_binding` does for a policy file (the publisher re-reads it from the source and refuses a
        # receipt that disagrees). A source that does not declare it adds no key.
        sys.path.insert(0, str(REPO))
        from scripts.ci import policy_source as _policy_source
        if _policy_source.declared_sliced_add(source):
            record["localSlicedAddQualification"] = {"declaration": "slicedAdd",
                                                     "sourceSha256": hashlib.sha256(source.encode("utf-8")).hexdigest()}
        # freeing:D3 end
        bundle = _py("pp-input", _pp_bundle, source, pp_entry_dir)
        if bundle is not None:
            commit = checkout_commit(forshor_tree)
        if board not in boards.BOARDS:
            raise Stop("tool-failure", "setup", f"unknown board {board!r}; the tree route ranks on {sorted(boards.BOARDS)}", deterministic=True)
        rules = boards.BOARDS[board]
        if lake is None:
            if not forshor_tree or not Path(forshor_tree).is_dir():
                raise Stop("tool-failure", "setup", "--forshor-tree must name a built ForShor checkout with the tree route")
            sys.path.insert(0, str(REPO / "scripts"))
            from tree_copy import core_exe_for
            core = core_exe_for(forshor_tree, source, EXE) != EXE
            lake = Lake(_prepare(Path(forshor_tree), workdir, source_bytes), timeout, core=core)
        logs = workdir / "logs"
        logs.mkdir(exist_ok=True)
        if sto_tree is not None and mirror_fn is None:        # the pin a tree's palette is admitted at: an environment error, known before any Lean runs
            from export_v2.readout_overlay import VERIFIER_PIN
            if (commit := checkout_commit(forshor_tree)) != VERIFIER_PIN:
                raise _pin_stop(commit, VERIFIER_PIN)

        built = lake.build(logs / "kernel.json")
        took("kernel", built)
        _judged(built, "kernel", "while checking the submission", source="build", files=classify.BUILD_FILES)

        printed = lake.exe([str(rules["n"])], logs / "document.json")
        took("document", printed)
        _judged(printed, "document", "while printing the submission", source="exe", files=(), failure=classify.DETERMINISTIC)
        document = _document(printed)
        if document.get("schema") == SHAVE_TREE_SCHEMA:
            # shave: the ancilla-free tree is bound and priced here; it publishes when the verifier pin offers `.shave`
            # COMPAT A5: the record names what publication re-checks (`publish.check_shave_record`): the bands' policy and the
            # board's point rules beside the bound prices; it is not publishable until the pin offers `.shave` and the document
            # prints the palette's `board_tables` (R:shave-pending, R:shave-tree-palette)
            from .publish import policy_json_of
            try:
                point_rules = _py("board", boards.check, document["raw"], board, expected=(boards.BoardRefused,))
            except boards.BoardRefused as refusal:
                raise Stop("refused", "board", str(refusal)) from None
            policy_json = _py("policy", policy_json_of, document["raw"])
            af_provider, af_record = _py("shave", shave_tree_priced, document, board, _policy_source.declared_leaf(source))
            record.update(printed=document, digest=digest_of(document["raw"]), route_variant="shave", policy=policy_json,
                          mode=policy_json["mode"], pointRules=point_rules,
                          shave=af_record)
            record.update(_py("selection", selection_record, document["raw"], document, source, provider=af_provider))
            # COMPAT A5 (DL18 prints `board_tables` on the shave tree): the palette's evidence, as a grow tree's, from the
            # kernel's printed check of the tables; a shave tree builds no widths module (its widths are native), so the
            # kernel block binds the printed full-board circuit instead (`shave_palette_binding`)
            if document.get("board_tables") is not None and (sto_tree is not None or mirror_fn is not None):
                envelope = _py("palette", _palette_gate, policy_json, sto_tree=sto_tree, workdir=workdir, mirror_fn=mirror_fn,
                               document=document, widths_sha256=shave_palette_binding(document),
                               forshor_commit=checkout_commit(forshor_tree))
                if envelope is not None:
                    record["envelope"] = envelope
            record["publishable"] = bool(record.get("envelope")) and board == "pp"
            return finish("success", "shave", "ancilla-free tree submission: the printed document agrees with the price")
        raw = document["raw"]
        record.update(printed=document, digest=digest_of(raw))

        (lake.tree / AUDIT).write_text(lean_modules.audit_source(raw), encoding="utf-8", newline="\n")
        audited = lake.lean(AUDIT, logs / "audit.json")
        took("audit", audited)
        _judged(audited, "audit", "in the audit module", source="json", files=(AUDIT.name,), failure=classify.DETERMINISTIC,
                sentence="the kernel did not bind the printed document to the submission: ")

        checked = _py("mirror", mirror.check_raw, raw)
        stats = {k: document[k] for k in ("well_formed", "nodes", "depth")}
        record["mirror"] = checked
        if not checked["admissible"] or {k: checked[k] for k in stats} != stats:
            raise Stop("tool-failure", "mirror", "the Python mirror disagrees with the kernel-checked submission", deterministic=True)
        record["shape"] = _py("shape", shape.summary_raw, raw)

        try:
            point_rules = _py("board", boards.check, raw, board, expected=(boards.BoardRefused,))
        except boards.BoardRefused as refusal:
            raise Stop("refused", "board", str(refusal)) from None
        record["pointRules"] = point_rules
        from export_v2 import point_rule
        from .publish import policy_json_of
        policy_json = _py("policy", policy_json_of, raw)
        record.update(policy=policy_json, mode=policy_json["mode"])
        pinned = False                  # the entry's proofs were kernel-checked at this run's ForShor commit
        if bundle is not None:
            from export_v2 import pp_input
            try:
                _py("pp-input", _check_pp_parent, bundle, digest=record["digest"], mode=policy_json["mode"], raw=raw, source=source,
                    expected=(pp_input.PPInputRefused,))
            except pp_input.PPInputRefused as refusal:
                raise Stop("refused", "pp-input", refusal.reason) from None
            pinned = commit is not None and _pp_commit(bundle) == commit
        record.update(_py("selection", selection_record, raw, document, source))

        if pricer is None:
            from export_v2 import tree_overlay

            def pricer(raw_, rules_, deltas_):
                return (tree_overlay.price_pp(raw_, rules_["n"], deltas_) if rules_["kind"] == "pp"
                        else tree_overlay.price_full(raw_, deltas_))
        priced = _py("price", pricer, raw, rules, list(DELTAS))
        record["price"] = json.loads(json.dumps(priced))
        lean_price = next((p for p in document["prices"] if p["n"] == rules["n"]), None)
        if lean_price is None:
            raise Stop("tool-failure", "price", f"ForShor printed no Lean-model price at the board width {rules['n']}", deterministic=True)

        # The palette gate needs the document, the policy and the sha-256 of the widths module's text, all known now: run it as a dry run (its
        # evidence goes to another directory, so a run that later stops leaves no envelope) before the Lean stages that cost minutes. The real
        # call after the widths proof is unchanged and sets `record["envelope"]`. With the PhaseProduct entry's envelope (`_reusable_palette`)
        # neither call runs.
        palette = None
        if pinned and (sto_tree is not None or mirror_fn is not None):
            from export_v2 import tree_overlay
            palette = _reusable_palette(bundle, policy_json, document, sha256_bytes(lean_modules.widths_source(
                rules["n"], _py("widths", tree_overlay.width_code, raw, rules["n"])).encode("utf-8")), commit)
        if palette is not None:
            taken("palette")
        elif sto_tree is not None or mirror_fn is not None:
            from export_v2 import tree_overlay
            try:
                _py("palette", _palette_gate, policy_json, sto_tree=sto_tree, workdir=workdir / "preflight", mirror_fn=mirror_fn, document=document,
                    widths_sha256=sha256_bytes(lean_modules.widths_source(
                        rules["n"], _py("widths", tree_overlay.width_code, raw, rules["n"])).encode("utf-8")),
                    forshor_commit=checkout_commit(forshor_tree))
            except Stop:                    # a refusal keeps the evidence the dry run wrote, for the diagnostics collected after a failed run
                if (workdir / "preflight" / "evidence").is_dir():
                    shutil.copytree(workdir / "preflight" / "evidence", workdir / "evidence", dirs_exist_ok=True)
                raise

        # The advisory estimate of the full-qubits proof's kernel work (`tree_route.workload`): recorded, logged, and named by any later limit stop.
        # It never changes a verdict (an estimator fault is only logged); `workload.REFUSE_ROWS` (None: off) is the one switch that would.
        try:
            from . import workload
            record["workload"] = workload.estimate(raw)
        except Exception as error:  # noqa: BLE001
            print(f"workload estimate unavailable: {type(error).__name__}: {error}", file=sys.stderr)
        else:
            print(workload.sentence(record["workload"]), file=sys.stderr)
            if workload.REFUSE_ROWS is not None and record["workload"]["rows"] >= workload.REFUSE_ROWS:
                raise Stop("unverified", "preflight", f"time limit reached before any proof was started: the estimated work of the full-qubits proof, "
                                                      f"{record['workload']['rows']:,} table-row evaluations, is more than the {workload.REFUSE_ROWS:,} "
                                                      f"this verifier starts", check="timeout")

        qubit_proof = None
        axioms = axiom_report(audited)
        required = list(lean_modules.OBLIGATIONS)
        if rules["kind"] == "pp":
            extra = priced["qubits"] - 2 * rules["n"]
            if extra < 0:
                raise Stop("tool-failure", "qubits", "the price claims fewer qubits than the two operands", deterministic=True)
            qubit_proof = {"module": "ForShor.ShorVerification.Submission.TreePolicyQubits",
                           "theorem": f"{lean_modules.QUBITS_NAMESPACE}.qubits", "n": rules["n"], "extra": extra,
                           "qubits": priced["qubits"], "source": lean_modules.qubits_source(rules["n"], extra)}
            entry_axioms = _reusable_proof(bundle, "qubitsProof", qubit_proof, lean_modules.QUBIT_OBLIGATIONS) if pinned else None
            if entry_axioms is not None:
                taken("qubits")
                axioms.update(entry_axioms)
            else:
                (lake.tree / QUBITS).write_text(lean_modules.qubits_source(rules["n"], extra), encoding="utf-8", newline="\n")
                proved = lake.lean(QUBITS, logs / "qubits.json")
                took("qubits", proved)
                _judged(proved, "qubits", "while proving the qubit count", source="json", files=(QUBITS.name,),
                        sentence="the kernel did not confirm the claimed qubit count: ")
                axioms.update(axiom_report(proved))
            required += list(lean_modules.QUBIT_OBLIGATIONS)
        from export_v2 import tree_overlay
        code = _py("widths", tree_overlay.width_code, raw, rules["n"])
        widths_source = lean_modules.widths_source(rules["n"], code)
        widths_proof = {"module": "ForShor.ShorVerification.Submission.TreePolicyWidths",
                        "theorem": f"{lean_modules.WIDTHS_NAMESPACE}.widths", "n": rules["n"], "code": code,
                        "source": widths_source, "sha256": sha256_bytes(widths_source.encode("utf-8"))}
        entry_axioms = _reusable_proof(bundle, "widthsProof", widths_proof, lean_modules.WIDTH_OBLIGATIONS) if pinned else None
        if entry_axioms is not None:
            taken("widths")
            axioms.update(entry_axioms)
        else:
            (lake.tree / WIDTHS).write_text(widths_source, encoding="utf-8", newline="\n")
            widths = lake.lean(WIDTHS, logs / "widths.json")
            took("widths", widths)
            _judged(widths, "widths", "while checking the tree's widths", source="json", files=(WIDTHS.name,),
                    sentence="the kernel did not confirm the widths the price uses: ")
            axioms.update(axiom_report(widths))
        required += list(lean_modules.WIDTH_OBLIGATIONS)
        record["widthsProof"] = widths_proof

        # The full board's qubit count, for the circuit it prices and TreePolicyCheck certifies (the balanced reference
        # circuit through the tree, `orderFinding_correct_balanced`): one peak extra at both exponent widths.
        extras = _py("full-qubits", full_extras or tree_overlay.full_peak_extras, raw)
        if len(set(extras.values())) != 1:
            raise Stop("tool-failure", "full-qubits", f"the full board's peak extra differs between the exponent widths "
                                                       f"({extras}); ForShor's claim states one number for both", deterministic=True)
        full_extra = next(iter(extras.values()))
        full_roots_ = [list(pair) for pair in (full_roots or tree_overlay.full_peak_roots)(raw)]
        full_source = lean_modules.full_qubits_source(full_extra, full_roots_)
        full_proof = {"module": "ForShor.ShorVerification.Submission.TreePolicyFullQubits",
                      "theorem": f"{lean_modules.FULL_QUBITS_NAMESPACE}.fullQubits", "extra": full_extra,
                      "roots": full_roots_, "source": full_source, "sha256": sha256_bytes(full_source.encode("utf-8"))}
        entry_axioms = _reusable_proof(bundle, "fullQubitsProof", full_proof, lean_modules.FULL_QUBIT_OBLIGATIONS) if pinned else None
        if entry_axioms is not None:
            taken("full-qubits")
            axioms.update(entry_axioms)
        else:
            (lake.tree / FULL_QUBITS).write_text(full_source, encoding="utf-8", newline="\n")
            full = lake.lean(FULL_QUBITS, logs / "full_qubits.json")
            took("full-qubits", full)
            _judged(full, "full-qubits", "while proving the full board's qubit count", source="json", files=(FULL_QUBITS.name,),
                    sentence="the kernel did not confirm the full board's qubit count: ")
            axioms.update(axiom_report(full))
        required += list(lean_modules.FULL_QUBIT_OBLIGATIONS)
        record["fullQubitsProof"] = full_proof

        if palette is not None:
            # the entry's envelope names the widths module it was checked with: this run's (proved or taken above), else it is not taken
            if palette["record"]["kernel"]["widthsModuleSha256"] != widths_proof["sha256"]:
                raise Stop("tool-failure", "palette", "the PhaseProduct entry's palette envelope names another widths module than this run's",
                           deterministic=True)
            envelope = palette
        else:
            envelope = _py("palette", _palette_gate, policy_json, sto_tree=sto_tree, workdir=workdir, mirror_fn=mirror_fn, document=document,
                           widths_sha256=widths_proof["sha256"], forshor_commit=checkout_commit(forshor_tree))
        if envelope is not None:
            record["envelope"] = envelope

        problems = check_axioms(axioms, required)
        if problems:
            if any("depends on" in p for p in problems):
                raise Stop("refused", "axioms", "; ".join(problems))
            raise Stop("tool-failure", "axioms", "; ".join(problems), deterministic=True)       # a missing axiom report is the platform's, not the submission's

        proofs_taken = [proof["theorem"] for stage, proof in (("qubits", qubit_proof), ("widths", widths_proof), ("full-qubits", full_proof))
                        if stage in reused]
        claim = {"kind": "tree", "board": board, "n": rules["n"], "model": priced["model"], "rule": priced["rule"],
                 "qubits": priced["qubits"], "qubitsProved": qubit_proof is not None,
                 "leaves": priced["leaf_calls"], "tWithoutRotations": priced["t_without_rotations"],
                 "rotations": priced["rotations"], "tree": stats, "shape": record["shape"],
                 "bands": [[b["threshold"], b["k"]] for b in raw["bands"]],
                 "pointRule": (point_rule.GENERAL if any(r["pointRule"] == point_rule.GENERAL for r in point_rules)
                               else point_rule.DYADIC),
                 "leanModel": {"resources": lean_price["resources"], "qubits": lean_price["qubits"],
                               "leaves": lean_price["leaves"]},
                 "assurance": "kernel-checked: C1-C4 per band, the thresholds, a well-formed tree, the correctness and "
                              "order-finding certificates at this submission"
                              + ("; and the live-peak qubit count at the board width (TreePolicyQubits.qubits)"
                                 if qubit_proof else "")
                              + "; the full board's balanced circuit, its certificate and its qubit count "
                                "(TreePolicyFullQubits.fullQubits)"
                              + (f"; {', '.join(proofs_taken)} kernel-checked at PhaseProduct entry {bundle['id'][:12]} (the same "
                                 "module text at the same ForShor commit) and reused here, not checked again at this submission"
                                 if proofs_taken else "")
                              + "; evaluated, not proved: the T count"
                              + ("" if qubit_proof else " and the qubit count")}
        record["publishable"] = bool(record.get("envelope")) and board == "pp"
        return finish("success", "full", "kernel-checked tree submission", axioms=axioms, obligations=required,
                      claim=claim, **({"qubitsProof": qubit_proof} if qubit_proof else {}))
    except Stop as stop:
        return finish(stop.status, stop.stage, _stop_detail(stop, record), fault=stop.fault, deterministic=stop.deterministic,
                      **({"check": stop.check} if stop.check else {}))
    except Exception as error:  # noqa: BLE001  (an exception no stage above accounted for: a stop of the verification, never a verdict)
        stop = _python_stop("toolchain", error, lambda: None)
        return finish(stop.status, stop.stage, _stop_detail(stop, record), fault=stop.fault, deterministic=stop.deterministic,
                      **({"check": stop.check} if stop.check else {}))


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--lean-policy", type=Path, required=True)
    parser.add_argument("--forshor-tree", type=Path, required=True)
    parser.add_argument("--workdir", type=Path, required=True)
    parser.add_argument("--board", choices=sorted(boards.BOARDS), default="pp")
    parser.add_argument("--timeout", type=float, default=7200.0)
    parser.add_argument("--sto-tree", type=Path, help="a built STO tree at the epoch's pins: the policy check of the bands")
    parser.add_argument("--verification-out", type=Path)
    parser.add_argument("--summary", type=Path, help="the optional summary.tex that goes with --lean-policy: checked against the shared rules "
                        "(evaluation/summary_tex.py) and carried in the verification, never compiled or run")
    parser.add_argument("--pp-entry", type=Path, help="the bundle `scripts/ci/pp_entry.py fetch` wrote for the PhaseProduct entry the file names "
                        "(`phaseProductEntry`): its policy must be this one, and its tree-only proofs are reused (export_v2/pp_input.py)")
    parser.add_argument("--out", type=Path)
    args = parser.parse_args(argv)
    summary_text = None
    if args.summary is not None:
        data, why = summary_tex.inspect_file(args.summary)
        if why or data is None:                  # a refusal of the file, before any Lean: the same stage and words as the band route's
            result = {"status": "refused", "phase": "summary", "detail": why or "summary.tex is missing"}
            if args.out:
                args.out.write_text(json.dumps({"status": "refused", "stage": "summary", "detail": result["detail"], "verified": False,
                                                "refused": True, "fault": classify.VERDICT, "claim": None}, indent=1) + "\n", encoding="utf-8")
            print(json.dumps({"status": "refused", "stage": "summary", "detail": result["detail"]}))
            return EXIT["refused"]
        summary_text = data.decode("utf-8")      # bytes in, bytes out: no newline translation, so the hash is the file's
    try:
        result = verify(args.lean_policy.read_bytes(), forshor_tree=args.forshor_tree, workdir=args.workdir,
                        board=args.board, timeout=args.timeout, sto_tree=args.sto_tree, summary=summary_text,
                        pp_entry_dir=args.pp_entry)
    except Exception as error:  # noqa: BLE001  (`verify` answers for every submission; a fault in its own set-up or reporting is a stop, never a verdict)
        stop = _python_stop("verification", error, lambda: None)
        result = {"status": stop.status, "phase": stop.stage, "detail": stop.detail, "check": stop.check, "fault": stop.fault,
                  "deterministic": stop.deterministic}
    summary = {"status": result["status"], "stage": result["phase"], "detail": result["detail"],
               **({"check": result["check"]} if result.get("check") else {}),
               **({"fault": result["fault"], "deterministic": bool(result.get("deterministic"))} if result.get("fault") else {})}
    if args.verification_out and result["status"] == "success":
        args.verification_out.write_text(json.dumps(result, indent=1) + "\n", encoding="utf-8")
    if args.out:
        args.out.write_text(json.dumps({**summary, "verified": result["status"] == "success",
                                        "refused": result["status"] == "refused",
                                        "claim": result.get("claim")}, indent=1) + "\n", encoding="utf-8")
    print(json.dumps(summary))
    return EXIT[result["status"]]


if __name__ == "__main__":
    raise SystemExit(main())

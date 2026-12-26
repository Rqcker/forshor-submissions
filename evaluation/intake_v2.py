#!/usr/bin/env python3
"""One submission, end to end: a policy (the submitted Lean file `Policy.lean`, or its site policy JSON) through the Lean checks to the v2 publisher (and so onto the boards).

    python intake_v2.py (--lean-policy Policy.lean | --policy P.json) --login HANDLE --pull N --tree STO_TREE --publisher-url URL
                        [--forshor-tree FORSHOR_CHECKOUT] [--workdir DIR] [--head-sha SHA] [--run-id ID] [--stage-timeout S]

This is the whole of "everything after the participant's policy exists", in one command a workflow can call (GitHub CI supplies the PR's login, number
and head commit, the Lean trees and the publisher's URL and token; nothing else is needed). It never runs anything a participant wrote except Lean
on the policy's own data:

  1. reads the policy and normalises it to the policy the engine prices (a declared width ladder and any other extra key are dropped, never passed to Lean).
     With `--lean-policy` the submission is the Lean file itself: ForShor's lexical gate runs on it, ForShor builds it (needs `--forshor-tree`) and the document it
     prints is the policy (exact widths and the default negation only; 2 <= k <= 8 per band); the document's bands are what the mirror and the pricing use;
  2. refuses the reserved handle, and a publisher whose epoch was built for a different model than this checkout's, BEFORE any compute;
  3. runs the STO mirror (PhaseProduct) or the PhaseTripleProduct harness at exact widths in the Lean tree at the epoch's pins: an envelope that is not
     accepted ends the run, with the stage and reason;
  4. for a PhaseProduct policy whose k are all at most 8, and when a ForShor checkout is given: (JSON input) writes ForShor's PolicyTemplate for it into a disposable
     copy of the checkout and builds it, or (Lean input) uses the build of step 1; prints ForShor's document and requires its bands to be the submitted bands and its own
     IR to price to the same T as the policy. A check that was attempted and fails ends the run. Without a checkout, or for a PhaseTripleProduct policy, the row carries no
     ForShor record (a Lean submission always has one);
  5. prices the policy once, then publishes it through `publish_v2_with_recovery` (the CI client): a conflict or transport error re-reads the live state
     and refreshes only what depends on it.

Exit status: 0 published (or already published), 1 refused (the result says why), 2 the run could not complete (a tool failed).
"""
from __future__ import annotations

import argparse
from contextlib import ExitStack
import datetime as dt
import hashlib
import json
import math
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE / "starter" / "pack" / "harness"))
sys.path.append(str(HERE.parent / "scripts"))                      # `memcap` (the shared deadline and process rules); appended so no script name shadows a module here

from publish import RetryPublication, request_json  # noqa: E402  (v1 helpers, unchanged)
from publish_v2 import ModelMismatch, ReservedHandle, policy_name, publish_v2_with_recovery  # noqa: E402
from export_v2.attempt import AttemptBusy, exclusive_attempt  # noqa: E402
from tree_route import guard  # noqa: E402  (the tree route's process-group guard: ForShor's own `lake` commands run under it too)
from export_v2.point_rule import GENERAL as GENERAL_POINTS  # noqa: E402
from export_v2 import phase_leaf  # noqa: E402  (the PhaseProduct leaf's one parser)
import summary_tex  # noqa: E402  (the shared rules for the optional summary.tex)
from policy_options import check_coherent_export, check_measured_full_run_export, check_no_full_run_export  # noqa: E402
import memcap  # noqa: E402  (one deadline for all Lean work, the slot rule, `lean_stop`)
from memcap import Deadline, StageBudgetExhausted  # noqa: E402

REPO = "zapatacomputing/forshor-submissions"
MAX_FORSHOR_K = 8           # a submission's bands take 2 <= k <= 8
MAX_LEAN_BYTES = 1_000_000  # the size limit of the submitted Lean file
MAX_POLICY_BANDS = 256     # the publisher's validators reject a policy with more bands, rather than truncating it, so this limit is shared and must not be raised alone

#: The mirror stages that are a RESOURCE STOP, not a verdict: they raise `Incomplete` (exit 2 with a stage and the
#: not-a-verdict sentence), never `Refused`, and never reach `write_receipt`. They are the stages the two checkers record for
#: a memory or time limit (`scripts/memcap.py:limit_rejection`, `apply_stop`). A checker record that is `incomplete` is a tool
#: failure or a deterministic stop, handled by `mirror_stop`.
INCOMPLETE_STAGES = ("memory", "timeout")

#: What a stop that running the same submission again cannot change says first. The same words as the tree route's note
#: (`tree_route.verify.DETERMINISTIC_NOTE`), placed at the start of the detail so that participant-derived text can only follow it.
DETERMINISTIC_NOTE = "[deterministic: running the same submission again gives the same result; it is not a verdict on the policy, report it to the maintainers]"


class Refused(Exception):
    """The submission was examined and does not qualify. `stage` names the check, `reason` says why."""

    def __init__(self, stage: str, reason: str):
        super().__init__(f"{stage}: {reason}")
        self.stage, self.reason = stage, reason


class Incomplete(RuntimeError):
    """The run could not complete: a limit (`stage` is `memory` or `timeout`), a tool failure, or, with `deterministic`, a stop that
    running the same policy again repeats. Never a verdict on the policy. A deterministic stop begins with `DETERMINISTIC_NOTE`."""

    def __init__(self, stage: str, reason: str, deterministic: bool = False):
        text = f"{stage}: {reason}. This is not a verdict on the policy."
        super().__init__(f"{DETERMINISTIC_NOTE} {text}" if deterministic else text)
        self.stage, self.deterministic = stage, deterministic


def check_band_limit(bands: Any) -> None:
    if isinstance(bands, (list, tuple)) and len(bands) > MAX_POLICY_BANDS:
        raise Refused("format", f"a policy may contain at most {MAX_POLICY_BANDS} bands; found {len(bands)}")


def normalise(policy_doc: Any) -> Dict[str, Any]:
    """Normalize a table policy. Ignore display/width metadata but never discard an explicit design selection."""
    from export_v2 import engine
    from policy_options import check_table_options
    try:
        check_table_options(policy_doc, allow_scratch_negation=False)      # freeing:I1
    except ValueError as error:
        raise Refused("format", str(error)) from error
    eng = engine.load()
    docs = eng.tables.policy_docs(policy_doc)
    if len(docs) != 1:
        raise Refused("format", f"expected one policy, found {len(docs)}")
    check_band_limit(docs[0].get("bands"))
    try:
        P = eng.tables.Policy.from_json(docs[0])
    except Exception as e:  # noqa: BLE001
        raise Refused("format", f"not an accepted policy: {e}")
    if not P.bands:
        raise Refused("format", "a policy needs at least one band (a bare leaf is not a submission; the Lean harness refuses it too)")
    return P.to_json()


def _point(p: Dict[str, Any]) -> str:
    """A ForShor point (`{"kind": "int", "z": z}` or a fraction with denominator m, 0 meaning infinity) in the site's spelling."""
    if p["kind"] == "int":
        return str(int(p["z"]))
    m = int(p["m"])
    return "inf" if m == 0 else f"{1 if m > 0 else -1}/{abs(m)}"


def policy_from_document(eng, doc: Dict[str, Any]):
    """The policy ForShor's printed document describes, as the engine's policy (its tables spelled as the site spells them)."""
    T = eng.tables
    return T.Policy(mode=T.PAIR, name="forshor-printed", bands=tuple(
        T.Band(int(b["threshold"]), T.Table.from_json({"mode": T.PAIR, "k": int(b["k"]), "point_order": [_point(p) for p in b["points"]],
                                                       "operations": b["ops"]})) for b in doc["bands"]))


def policy_from_shave_document(eng, doc: Dict[str, Any]):
    """The band policy a `.shave` document lowers (`bands: [{threshold, k, point_order}]`, ForShor `AFRecords.bandsJson`:
    the bands `ofPolicyShaved P` lowers with) as the engine's policy. The document prints points and no program, and the AF
    circuit reads only the points, so each table takes `shave_law.canonical_program` as its operations; a document in the
    older spelling (`points`, `ops`) is read as it is."""
    from export_v2 import shave_law
    bands = doc["bands"]
    if all(isinstance(b, dict) and "ops" in b for b in bands):
        return policy_from_document(eng, doc)
    T = eng.tables
    out = []
    for b in bands:
        pts = [shave_law.parse_point(p) for p in b["point_order"]]
        out.append(T.Band(int(b["threshold"]), T.Table.from_json({
            "mode": T.PAIR, "k": int(b["k"]), "point_order": list(b["point_order"]),
            "operations": shave_law.canonical_program(int(b["k"]), pts)})))
    return T.Policy(mode=T.PAIR, name="forshor-printed-shave", bands=tuple(out))


def policy_from_ptp_document(eng, doc: Dict[str, Any]):
    """The PhaseTripleProduct policy ForShor's PTP executable printed, as the engine's policy (same spelling of points and operations as the PhaseProduct document)."""
    T = eng.tables
    return T.Policy(mode=T.TRIPLE, name="forshor-printed-ptp", bands=tuple(
        T.Band(int(b["threshold"]), T.Table.from_json({"mode": T.TRIPLE, "k": int(b["k"]), "point_order": [_point(p) for p in b["points"]],
                                                       "operations": b["ops"]})) for b in doc["bands"]))


def forshor_record(eng, P, doc: Dict[str, Any], pin: str) -> Dict[str, Any]:
    """`verification.forshorPolicy` for a PhaseProduct policy, from ForShor's printed document: its bands are the submitted bands and its own IR
    prices to the same single-run T as the policy does (the site's two agreement checks). Raises Refused when either fails."""
    from export_v2.evidence import FORSHOR_CLAIM
    require_legacy_export(check_no_full_run_export, doc)
    sys.path.insert(0, str(eng.engine_dir))
    from site_engine import DEFAULT_DELTA
    from site_engine import fullalg as fa
    # freeing:integration begin -- the policy is priced under the negation method the printed document names (`price_document` reads
    # the same field), or the scratch negation's lower T would never agree with ForShor's own IR
    negation = doc.get("negation", "oneQubit")
    if negation not in ("oneQubit", "scratch"):
        raise Refused("forshor", f"ForShor's printed document names the negation method {negation!r}, which is neither 'oneQubit' nor 'scratch'")
    # freeing:integration end
    printed = policy_from_document(eng, doc)
    bands_agree = [(b.threshold, b.table.k, b.table.digest) for b in printed.bands] == [(b.threshold, b.table.k, b.table.digest) for b in P.bands]
    rule = fa.doc_width_rule(doc)
    t_document = float(fa.price_document(doc, 2048, DEFAULT_DELTA)["T"])
    t_policy = float(fa.price_full(P, 2048, DEFAULT_DELTA, detail=False, rule=rule, negation=negation)["T"])     # freeing:integration
    ir_agrees = t_document == t_policy
    if not bands_agree:
        raise Refused("forshor", "the bands ForShor printed are not the submitted bands (the PhaseProduct document ForShor printed at the ForShor check)")
    if not ir_agrees:
        raise Refused("forshor", f"ForShor's own IR prices to {t_document!r} T, the policy to {t_policy!r} T")
    return {"verified": True, "bandsAgree": True, "irPriceAgrees": True, "claim": FORSHOR_CLAIM, "forshorCommit": pin}


#: Why a policy on non-dyadic points needs ForShor's build (`export_v2.point_rule`, the `general-kernel` path).
POINTS_NEED_KERNEL = ("a table with a point other than 0, infinity or a signed power of two or its reciprocal is admitted "
                      "by ForShor's kernel check of the tables (and the STO contract without its point clause)")


def general_points_planned(policy_json: Dict[str, Any], printed: Any, forshor_tree: Optional[Path]) -> Optional[str]:
    """Before the mirror: None when the policy takes the STO path or ForShor's kernel check has run or will run on it;
    otherwise why the general path cannot admit it. A PhaseTripleProduct policy takes the same path (its own harness):
    it needs the document ForShor printed for the submitted Lean file, because there is no template to build one from."""
    from export_v2 import point_rule
    if point_rule.policy_rule(policy_json) != point_rule.GENERAL:
        return None
    triple = policy_json.get("mode") == "PhaseTripleProduct"
    if printed is not None or (not triple and forshor_tree and max(b["k"] for b in policy_json["bands"]) <= MAX_FORSHOR_K):
        return None
    bad = point_rule.non_dyadic_points(policy_json["bands"])
    return (f"{'; '.join(bad[:6])}{' (and more)' if len(bad) > 6 else ''}: {POINTS_NEED_KERNEL}, and this run has no "
            + ("ForShor build (submit the Lean file)" if triple
               else f"ForShor build (submit the Lean file, or give a ForShor checkout and 2 <= k <= {MAX_FORSHOR_K})"))


def require_kernel_checked_points(eng, P, printed: Any) -> None:
    """The `general-kernel` path: the verification must carry the document ForShor printed (PhaseProduct, or
    PhaseTripleProduct for a PhaseTripleProduct policy), for exactly these bands (thresholds, arities and tables). Raises Refused."""
    triple = P.mode == eng.tables.TRIPLE
    # a `.shave` PhaseTripleProduct document (forshor.shave/v2 with its `policy_schema` the PTP submission's, B21's
    # production print) is ForShor's PTP document too: the same bands, the same board_check
    is_ptp_doc = isinstance(printed, dict) and (str(printed.get("schema", "")).startswith("forshor.ptp-") or str(
        printed.get("policy_schema", "")).startswith("forshor.ptp-"))
    if not isinstance(printed, dict) or not isinstance(printed.get("bands"), list) or is_ptp_doc != triple:
        raise Refused("points", f"{POINTS_NEED_KERNEL}, and the verification carries no "
                                f"{'PhaseTripleProduct' if triple else 'PhaseProduct'} document ForShor printed")
    try:
        kernel = [(b.threshold, b.table.k, b.table.digest) for b in (policy_from_ptp_document if triple else policy_from_document)(eng, printed).bands]
    except Exception as error:  # noqa: BLE001
        raise Refused("points", f"{POINTS_NEED_KERNEL}, and the document ForShor printed does not read as a policy: {error}") from error
    if kernel != [(b.threshold, b.table.k, b.table.digest) for b in P.bands]:
        raise Refused("points", f"{POINTS_NEED_KERNEL}, and the bands ForShor printed are not the submitted bands")


def require_general_kernel(eng, P, printed: Any, kernel: Dict[str, Any]) -> None:
    """At publication, for the `general-kernel` path: the printed document is ForShor's for exactly these bands and its
    `board_check` names the theorem and the ladder the evidence's kernel record carries. Raises Refused."""
    from export_v2 import point_rule
    require_kernel_checked_points(eng, P, printed)
    try:
        printed_kernel = point_rule.kernel_block(printed.get("board_check"), kernel.get("forshorCommit"), P.mode, kernel.get("exactLadder"))
    except point_rule.PointRuleError as error:
        raise Refused("points", f"{POINTS_NEED_KERNEL}: {error}") from error
    if printed_kernel["exactLadder"] != kernel.get("exactLadder"):
        raise Refused("points", f"{POINTS_NEED_KERNEL}, and the document's board_check is not the evidence's kernel record")
    if P.mode == eng.tables.TRIPLE:
        # a PhaseTripleProduct document prints no ladder (its board_check carries the evidence's own): the ladder the kernel
        # record names must be the one these printed bands determine (`point_rule.check_policy`), so an evidence record for
        # another ladder (or another subject's) is refused here, not taken on its word
        cross = point_rule.check_policy(P.to_json(),
                                        point_rule.BOARD_WIDTH)
        if cross.get("verdict") != "accepted" or cross.get("exact_ladder") != kernel.get("exactLadder"):
            raise Refused("points", f"{POINTS_NEED_KERNEL}, and the evidence's exact ladder {kernel.get('exactLadder')} is "
                                    f"not the one the printed bands determine ({cross.get('exact_ladder')})")


#: The refusal when ForShor's build of a policy on non-dyadic points fails at `board_check`.
BOARD_CHECK_FAILED = ("ForShor's kernel check of the board's contract failed (PolicySubmission.board_check: "
                      "Shor.Board.obligation): a table fails STO's per-table contract without its point clause, or the "
                      "exact-width threshold rule fails at width 2048. ")


def general_kernel_envelope(policy_json: Dict[str, Any], printed: Any, forshor_tree: Path, workdir: Path, tree: Path,
                            timeout: int = 7200, log: Callable[[str], None] = lambda s: None,
                            deadline: Optional[Deadline] = None) -> Dict[str, Any]:
    """The `general-kernel` path's evidence. ForShor's build of the submission has kernel-checked `board_check` (every
    band's contract without `validPoint?`, the threshold rule, the widths) and printed it; here `lean_lib
    PolicyBoardLadder` is built in the same ForShor copy with the exact ladder as a literal (`board_ladder`, decided by
    the kernel), and the Python cross-check (`point_rule.check_policy`) must agree with both. The verdict is the
    kernel's: a missing kernel record is a refusal at `points`; a disagreement between the checkers, or a checkout that is not the pinned
    verifier, is a deterministic `Incomplete`, never a refusal of the policy."""
    from export_v2 import evidence, point_rule
    from export_v2.readout_overlay import VERIFIER_PIN
    actual, dirty = checkout_state(forshor_tree)
    if actual != VERIFIER_PIN or dirty:
        raise Incomplete("setup", f"{POINTS_NEED_KERNEL}: it is compiled in the pinned verifier (ForShor {VERIFIER_PIN[:7]}), "
                                  f"and this checkout is {actual[:7]}{' with local changes' if dirty else ''}", deterministic=True)
    mode = policy_json.get("mode")
    flavour = point_rule.FLAVOUR[mode]
    cross = point_rule.check_policy(policy_json, point_rule.BOARD_WIDTH)
    try:
        # (a PhaseTripleProduct document prints no ladder: the cross-check's is the one the kernel is asked to prove; a cross-check
        # that refused has none, and the disagreement below is then the finding, whatever the placeholder)
        kernel = point_rule.kernel_block(printed.get("board_check") if isinstance(printed, dict) else None, actual, mode,
                                         cross.get("exact_ladder") or [{"width": point_rule.BOARD_WIDTH, "k": None}])
    except point_rule.PointRuleError as error:
        raise Refused("points", f"{POINTS_NEED_KERNEL}: {error}") from error
    if cross["verdict"] != "accepted" or cross["exact_ladder"] != kernel["exactLadder"]:
        rej = cross.get("rejection") or {}
        raise Incomplete("unverified", "ForShor's kernel accepted the policy, but the Python cross-check "
                         + (f"refused it at {rej.get('stage')}: {rej.get('reason')}" if cross["verdict"] != "accepted"
                            else f"computes the ladder {cross['exact_ladder']}, not the kernel's {kernel['exactLadder']}"), deterministic=True)
    built_tree = Path(workdir).resolve() / "forshor-tree"
    module = built_tree / "ForShor" / "ShorVerification" / "Submission" / f"{flavour['library']}.lean"
    if not module.parent.is_dir():
        raise Incomplete("setup", "the ForShor build's copy is missing, so the exact ladder cannot be kernel-checked")
    source = point_rule.ladder_module(kernel["exactLadder"], mode)
    module.unlink(missing_ok=True)
    module.write_text(source)
    board_log = Path(workdir).resolve() / "forshor-board.log"
    log("  ForShor's kernel: the exact ladder (lake build PolicyBoardLadder) ...")
    with exclusive_attempt(Path(workdir).resolve() / ".forshor-build.lock") as lock_fd:
        built = _guarded_lake(["lake", "build", flavour["library"]], built_tree, timeout, lock_fd, board_log,
                              "the kernel check of the exact ladder", f"the kernel check of the exact ladder reached its {timeout:g}s time limit", deadline)
    if built.returncode != 0:
        text = board_log.read_text(errors="replace")
        _not_a_verdict(built.returncode, text, "the kernel check of the exact ladder")
        raise Incomplete("unverified", "ForShor's kernel did not confirm the exact ladder that its document and the Python "
                                       "cross-check agree on: " + lean_build_errors(text), deterministic=True)
    kernel["theorems"] = list(flavour["theorems"])
    kernel["ladderModuleSha256"] = hashlib.sha256(source.encode()).hexdigest()
    try:
        return evidence.general_envelope(policy_json, tree, Path(workdir) / "evidence", kernel)
    except evidence.Unverified as error:
        raise Incomplete("unverified", str(error), deterministic=True) from None


#: What ForShor builds for each kind of Lean submission: the file's name in ForShor's tree, the targets, the executable and its arguments.
#: PhaseProduct: `PolicyTemplate.lean`, document printed under `--balanced`. PhaseTripleProduct: `PTPPolicyTemplate.lean`, no IR.
FORSHOR_KINDS = {
    "pp": ("PolicyTemplate.lean", ["PolicySubmission", "forshor_policy_submission"], ["forshor_policy_submission", "--balanced"]),
    "ptp": ("PTPPolicyTemplate.lean", ["PTPPolicySubmission", "forshor_ptp_policy_submission"], ["forshor_ptp_policy_submission"]),
}


def lean_kind(lean_text: str) -> str:
    """`"pp"` or `"ptp"`: the board a submitted `Policy.lean` is for, from the namespace it declares (exactly one of the two)."""
    sys.path.insert(0, str(HERE.parent))
    from scripts.ci.policy_source import declared_boards
    boards = declared_boards(lean_text)      # comment-stripped, as the source gate reads it
    pp, ptp = "PolicySubmission" in boards, "PTPPolicySubmission" in boards
    if bool(pp) == bool(ptp):
        # Which of the two mistakes it is decides the edit: a file with neither is missing the declaration, a file with
        # both has to drop one. One message for the two sent half the participants to the wrong line.
        raise Refused("format", "the Lean file must declare exactly one of `namespace PolicySubmission` (PhaseProduct) and "
                                "`namespace PTPPolicySubmission` (PhaseTripleProduct); this file declares "
                                + ("both" if pp else "neither"))
    return "ptp" if ptp else "pp"


def _without_default_selectors(source: str) -> str:
    """The comment-stripped source with its explicit default selector declarations removed (an explicit default token, i.e.
    `.rossSelinger`, `.reference` and `{ readout := .coherent }`, is identical to omission). The recogniser is `scripts/ci/policy_source.py`'s, so the
    CI source gate, this intake and the publisher re-check cannot disagree; any other mention of a selector is left in the text for the refusals below."""
    sys.path.insert(0, str(HERE.parent))
    from scripts.ci.policy_source import strip_lean_comments, without_default_selectors
    return without_default_selectors(strip_lean_comments(source))


def _selector_cause(residual: str, selector: str) -> tuple:
    """(line, cause) for the first remaining mention of `selector`, in the source gate's three cause classes.

    The classifier is `scripts/ci/policy_source.py`'s, as the recogniser above is, so the CI source gate, this intake
    and the publisher re-check cannot disagree about WHICH cause refused: a non-default selection is a valid request on
    the wrong route, a mis-written default only has to be rewritten, and a bare mention has to be deleted. Those are
    three different participant actions. Classification happens after the refusal is decided and changes nothing about
    which sources are refused."""
    sys.path.insert(0, str(HERE.parent))
    from scripts.ci.policy_source import selector_cause
    return selector_cause(residual, selector)


def refuse_unqualified_design(source: str) -> None:
    """Refuse a `submittedDesign` declaration on a check that does not price the semiclassical readout.

    The message is the CI source gate's own (`policy_source.declared_readout`) for anything that is not one of the two
    accepted forms, so the pre-build and the intake refusal name the same line and the same rule. The semiclassical
    readout in its accepted form is refused here only because this check was run without the readout."""
    residual = _without_default_selectors(source)
    if re.search(r"(?<![\w'])submittedDesign(?![\w'])", residual):
        sys.path.insert(0, str(HERE.parent))
        from scripts.ci.policy_source import READOUT_REFUSAL, READOUT_UNPRICED_CAUSE, declared_readout
        try:
            declared_readout(source)
        except ValueError as error:
            raise Refused("format", str(error)) from error
        number = residual.count("\n", 0, re.search(r"(?<![\w'])submittedDesign(?![\w'])", residual).start()) + 1
        raise Refused("format", f"{READOUT_REFUSAL}: line {number}, {READOUT_UNPRICED_CAUSE}")


def require_semiclassical_declared(source: str) -> None:
    """Refuse a measured (semiclassical) receipt whose Lean file does not declare the semiclassical readout, in the one
    shipped form (`policy_source.declared_readout`, the source gate's own recogniser). Raises `Refused`."""
    sys.path.insert(0, str(HERE.parent))
    from scripts.ci.policy_source import declared_readout
    try:
        declared = declared_readout(source)
    except ValueError as error:
        raise Refused("format", str(error)) from error
    if declared != "semiclassical":
        raise Refused("format", "the verification carries a measured (semiclassical) export, but its Lean file does not declare the semiclassical readout "
                                "(`def submittedDesign : Shor.SubmissionDesign := { readout := .semiclassical }`)")


#: The leading sentence of the refusal for a `submittedPrimitive` declaration on a scored submission.
PRIMITIVE_SOURCE_REFUSAL = "submittedPrimitive is not accepted for a scored submission"


def refuse_unqualified_primitive(source: str) -> None:
    """The standing refusal for every ORDINARY route: byte-identical, and still called wherever a primitive is not
    being qualified. `policy_from_lean(..., qualify_primitive=True)` is the separate local route, which does not
    publish, that the message points at (`scripts/ci/policy_source._SELECTOR_CAUSES`, `docs/CLI.md`).

    The explicit default is NOT a selection: `_without_default_selectors` consumes `def submittedPrimitive :
    Shor.PrimitiveSynthesis := .rossSelinger` first (recognised by
    `policy_source.default_selectors`), so an explicit default reaches this refusal on no route and is
    priced exactly as writing nothing is."""
    residual = _without_default_selectors(source)
    if re.search(r"(?<![\w'])submittedPrimitive(?![\w'])", residual):
        number, cause = _selector_cause(residual, "submittedPrimitive")
        raise Refused("format", f"{PRIMITIVE_SOURCE_REFUSAL}: line {number}, {cause}")


#: `submittedPrimitive := .catalyticB2` on the readout route is priced on the FULL order-finding board
#: (`export_v2.full_board_primitive`), beside a full-run design or the HRS-PP-hybrid, sharing the run's one gradient.
#: Accepted only in the shipped form (one public `def` at column 0, the value on the line, declared once).
FULL_BOARD_PRIMITIVE_FORMS = {"catalyticB2": "def submittedPrimitive : Shor.PrimitiveSynthesis := .catalyticB2",
                              "adaptiveB3": "def submittedPrimitive : Shor.PrimitiveSynthesis := .adaptiveB3"}
FULL_BOARD_PRIMITIVE_FORM = FULL_BOARD_PRIMITIVE_FORMS["catalyticB2"]
#: The compiled selector each form prints (`PrimitiveSynthesis.attest .catalyticB2 .pp`, `.adaptiveB3 .pp`).
FULL_BOARD_PRIMITIVE_SELECTIONS = {
    "catalyticB2": {"schema": "forshor.primitive-selection/v1", "scope": "pp", "backend": "catalytic-b2"},
    "adaptiveB3": {"schema": "forshor.primitive-selection/v1", "scope": "pp", "backend": "adaptive-b3"}}
FULL_BOARD_PRIMITIVE_SELECTION = FULL_BOARD_PRIMITIVE_SELECTIONS["catalyticB2"]
#: adaptiveB3 (a repeat-until-success probe atlas) RANKS on the full order-finding board: on the reference run
#: (`export_v2.full_board_b3`, the probe at every phase site catalyticB2 kicks) and with the ancilla-free lowering
#: (`submittedOverflow := .shave`, the AF-B3 kick form priced by `export_v2.shave_kick.price_full`). Its row carries
#: `rankedTKind: "expectedAdaptive"`, so whatever reads `rankedT` knows it got an expected count. Where the atlas cannot
#: certify the run's sites within the rotation pool, the price says so (`R:kick-b3-atlas`).
#: The binding mismatch, as for the comparator and the full-run design.
FULL_BOARD_PRIMITIVE_MISMATCH = "the compiled full-board primitive does not match the submitted Lean file"


def full_board_primitive_declared(source: str) -> Optional[str]:
    """The primitive (`"catalyticB2"`) the submitted source declares in its shipped form
    (`FULL_BOARD_PRIMITIVE_FORMS`) as its only mention of `submittedPrimitive`, directly inside
    `namespace PolicySubmission` (a tree's `TreePolicySubmission`), or None: omission, the explicit default (consumed first), or any other mention, which
    is left to `refuse_unqualified_primitive`'s three cause classes. `.adaptiveB3` in the same form is a full-board
    form too (on the reference run by `export_v2.full_board_b3`). The uniform PhaseProduct leaf (`submittedPhaseLeaf := .uniform`) is catalyticB2 and
    prints its selector, so it is `"catalyticB2"` here too (`leaf_declared`). Raises `Refused`.

    The recogniser is the CI source gate's (`policy_source.declared_full_board_primitive`), the same one the verifier
    job reads to ask for the readout route's build."""
    if (leaf_declared(source) or {}).get("form") == "uniform":
        return "catalyticB2"
    sys.path.insert(0, str(HERE.parent))
    from scripts.ci.policy_source import declared_full_board_primitive
    declared = declared_full_board_primitive(source)
    return declared if declared in FULL_BOARD_PRIMITIVE_FORMS else None


def check_full_board_primitive_binding(document: Any, declared: str) -> None:
    """The compiled selector is exactly the one the declared primitive prints (`FULL_BOARD_PRIMITIVE_SELECTIONS`).
    Raises `Refused`."""
    present = isinstance(document, dict) and PRIMITIVE_KEY in document
    if not present:
        raise Refused("format", f"{FULL_BOARD_PRIMITIVE_MISMATCH}: the file declares .{declared} and the export names none")
    if document[PRIMITIVE_KEY] != FULL_BOARD_PRIMITIVE_SELECTIONS[declared]:
        raise Refused("format", f"{FULL_BOARD_PRIMITIVE_MISMATCH}: the file declares .{declared} and the export names "
                                f"{document[PRIMITIVE_KEY]!r}")


def primitive_overlay_name(selection: Dict[str, Any]) -> str:
    """The primitive a compiled full-board selector names (the archive's `fullPrimitive` axis)."""
    return {"catalytic-b2": "catalyticB2", "adaptive-b3": "adaptiveB3"}[selection["backend"]]


def without_primitive(document: Any) -> Any:
    """The compiled document without `submitted_primitive`: what the readout, comparator and record gates rule on once the
    full-board selector itself is bound (`check_full_board_primitive_binding`)."""
    if not isinstance(document, dict) or PRIMITIVE_KEY not in document:
        return document                         # no primitive: the very object, so every other route is unchanged
    return {k: v for k, v in document.items() if k != PRIMITIVE_KEY}


#: The PhaseProduct leaf (`export_v2.phase_leaf`). Its compiled key is printed by the readout route's build only (`--readout
#: submitted`), as the full-board primitive's is; every other route refuses a declared leaf by name.
LEAF_KEY = phase_leaf.LEAF_KEY
# freeing:SP begin -- the signed-product leaf (`export_v2/signed_product_leaf.py`): this layer's names for it, held here once
SHELL_LEAF_FORM = "signed_product"
SHELL_LEAF_CLASS = "R:" + "signed-product"      # the stem of the refusal ids of this leaf
# freeing:SP end
LEAF_SOURCE_REFUSAL = "submittedPhaseLeaf is not accepted on this route"
LEAF_NEEDS_SUBMITTED_READOUT = ("a PhaseProduct leaf is compiled with `--balanced --readout submitted`, the readout route's "
                                "build, and this check was run without the readout")
LEAF_EXPORT_REFUSAL = "a compiled PhaseProduct leaf is not admitted by this route"
LEAF_BINDING_MISMATCH = "the compiled PhaseProduct leaf does not match the submitted Lean file"
LEAF_PUBLICATION_REFUSAL = "this PhaseProduct leaf result is not published"


def leaf_declared(source: str) -> Optional[Dict[str, Any]]:
    """The PhaseProduct leaf the submitted source declares, by the CI source gate's own recogniser
    (`policy_source.check_leaf_selector`): None (omitted, or the explicit default `.rotations .rossSelinger`), or its
    declaration. Raises `Refused` with the gate's message otherwise."""
    sys.path.insert(0, str(HERE.parent))
    from scripts.ci.policy_source import check_leaf_selector, strip_lean_comments
    try:
        return check_leaf_selector(strip_lean_comments(source))
    except ValueError as error:
        raise Refused("format", str(error)) from error


def _leaf_of_declaration(declared: Optional[Dict[str, Any]]) -> Optional[phase_leaf.Leaf]:
    if declared is None:
        return None
    if declared["form"] == "rotations":
        return phase_leaf.Leaf("rotations", method=declared["method"])
    if declared["form"] == "uniform":
        return phase_leaf.Leaf("uniform")
    if declared["form"] == SHELL_LEAF_FORM:         # freeing:SP
        from export_v2 import signed_product_leaf
        return signed_product_leaf.SignedProductLeaf()
    return phase_leaf.Leaf("cma", max_error=f"{declared['units']}e-{declared['scale']}",
                           max_leaf_bits=declared["maxLeafBits"], rest=declared["rest"])


def compiled_leaf(document: Any) -> Optional[phase_leaf.Leaf]:
    """`phase_leaf.parse_leaf`, its refusals as `Refused`."""
    # freeing:F2 begin
    from export_v2 import ptp_leaf_overlay
    parse = ptp_leaf_overlay.parse_leaf if ptp_leaf_overlay.is_ptp_document(document) else phase_leaf.parse_leaf
    # freeing:F2 end
    # freeing:SP begin -- the signed-product form is read (and refused on a PhaseTripleProduct document) by its own reader
    from export_v2 import signed_product_leaf
    if isinstance(document, dict) and signed_product_leaf.is_form(document.get(phase_leaf.LEAF_KEY)):
        parse = signed_product_leaf.parse_leaf
    # freeing:SP end
    try:
        return parse(document)
    except phase_leaf.LeafRefused as error:
        raise Refused("format", str(error)) from error


def check_leaf_binding(document: Any, declared: Optional[Dict[str, Any]]) -> Optional[phase_leaf.Leaf]:
    """A compiled PhaseProduct leaf is the one the submitted source declares: the export carries `LEAF_KEY` exactly when
    the file declares a printing leaf (`.rotations m` with m not Ross-Selinger, or `.cma`), and then the same form,
    method, ceiling (as a number), cutoff and rest. The uniform leaf prints the legacy primitive selector, bound by
    `check_full_board_primitive_binding`. Returns the bound printed leaf, or None. Raises `Refused`."""
    leaf = compiled_leaf(document)
    want = _leaf_of_declaration(declared)
    printed = leaf if leaf is not None and leaf.printed else None
    if want is None or not want.printed:
        if printed is not None:
            raise Refused("format", f"{LEAF_BINDING_MISMATCH}: the export names a {printed.form} leaf the file does not "
                                    "declare")
        return None
    if printed is None:
        raise Refused("format", f"{LEAF_BINDING_MISMATCH}: the file declares a {want.form} leaf and the export names none")
    if printed.declared() != want.declared() or printed.form != want.form:
        raise Refused("format", f"{LEAF_BINDING_MISMATCH}: the file declares {want.declared()} and the export names "
                                f"{printed.declared()}")
    return printed


# freeing:H3 begin -- the selective kick (`export_v2/kick_overlay.py`): this layer's names for it
KICK_CLASS = "R:" + "kick"      # the stem of the refusal ids of this option


def check_kick_beside(document: Any) -> None:
    """A compiled export naming a selective kick names nothing it is not priced with: the semiclassical readout (the measured run),
    the reference multiplier topology, no QFT family choice, no catalytic step, no synthesis method, no hybrid, approximate-QFT
    driver, full-board primitive or PhaseProduct leaf. Raises `Refused`."""
    from export_v2 import kick_overlay, ptp_leaf_overlay
    try:
        selection = document.get(FULL_RUN_KEY) if isinstance(document, dict) else None
        rest, kicks = kick_overlay.split_kicks(selection)
    except ValueError as error:
        raise Refused("format", str(error)) from error
    if not kicks:
        return
    why = None
    if ptp_leaf_overlay.is_ptp_document(document):
        why = (f"{KICK_CLASS}-ptp", "a selective kick is a PhaseProduct design; the PhaseTripleProduct board has no order-finding run")
    elif document.get("submitted_readout") != "semiclassical" or document.get("schema") != "forshor.policy-submission-semiclassical/v1":
        why = (f"{KICK_CLASS}-route", "a selective kick is priced beside the semiclassical readout only")
    elif any(key in document for key in (COMPARATOR_KEY, AQFT_KEY, PRIMITIVE_KEY, LEAF_KEY)):
        why = (f"{KICK_CLASS}-design", "a selective kick is not priced beside the HRS-PP-hybrid, an approximate-QFT driver, a "
                                       "full-board primitive or a PhaseProduct leaf")
    else:
        body = rest.get("design") if isinstance(rest, dict) else None
        steps = body.get("phase_product") if isinstance(body, dict) else None
        qft = body.get("qft") if isinstance(body, dict) else None
        methods = ("fallback", "mixed_fallback", "direct")
        if isinstance(body, dict) and (body.get("synthesis") or any(isinstance(v, dict) and "rotation_backend" in v for v in (qft or {}).values())
                                       or any(isinstance(v, dict) and v.get("backend") in methods for v in (steps or {}).values())):
            why = (f"{KICK_CLASS}-method", "a selective kick is not priced beside a synthesis method")
        elif not isinstance(body, dict) or body.get("modmul", "reference") != "reference" or qft or any(
                not (isinstance(v, dict) and v == {"backend": "ross_selinger"}) for v in (steps or {}).values()):
            why = (f"{KICK_CLASS}-design", "a selective kick is priced on the reference multiplier topology beside no QFT family "
                                           "choice and no catalytic step")
    if why:
        raise Refused("format", f"{why[0]}: {why[1]}")
# freeing:H3 end


def check_leaf_beside(document: Any) -> None:
    """A compiled export naming a printed PhaseProduct leaf names nothing it is not priced with: a multiplier topology, a
    qualified profile or, beside the HRS-PP-hybrid, any `step4` field (`R:leaf-design`), an approximate-QFT driver on
    the reference multiplication beside any leaf, or beside a cma leaf on either multiplication (`R:leaf-aqft`).
    Raises `Refused`."""
    leaf = compiled_leaf(document)
    if leaf is None or not leaf.printed:
        return
    # freeing:SP begin -- the signed-product leaf is not priced beside an approximate-QFT driver, on either multiplication
    if leaf.form == SHELL_LEAF_FORM and AQFT_KEY in document:
        raise Refused("format", f"{SHELL_LEAF_CLASS}-aqft: a signed-product PhaseProduct leaf is not priced beside an approximate-QFT driver")
    # freeing:SP end
    selection = document.get(FULL_RUN_KEY)
    if isinstance(selection, dict):
        body = selection.get("design")
        profile = selection.get("profile")
        if leaf.form == "cma" and measured_shave_profile(document) is not None:
            return  # The checked quotient form overrides only its own steps and families.
        modmul = body.get("modmul", "reference") if isinstance(body, dict) else "reference"
        if (profile is not None and profile != "reference") or modmul != "reference":
            raise Refused("format", f"R:leaf-design: a {leaf.form} PhaseProduct leaf is priced on the reference multiplier "
                                    f"topology, and the full-run selection names {profile or modmul!r} (Lean's "
                                    "leafAttestable)")
        steps = body.get("phase_product") if isinstance(body, dict) else None
        # freeing:H5 begin -- a `step4` that is a synthesis method names the hybrid's own P4 sites; anything else stays refused
        if COMPARATOR_KEY in document and isinstance(steps, dict) and "step4" in steps \
                and not _hybrid_compose().step4_is_method(steps["step4"]):
            # freeing:H5 end
            raise Refused("format", f"R:leaf-design: a {leaf.form} PhaseProduct leaf beside the HRS-PP-hybrid covers the "
                                    "hybrid's own Step 4 products, and the full-run selection names `step4`, the scratch "
                                    "comparator's product, which the hybrid removes (Lean's leafHybridStep4Field); "
                                    "remove `step4` from submittedFullRunDesign")
    if AQFT_KEY not in document:
        return
    # freeing:C1 begin -- beside the hybrid the driver is its cuts: every leaf form is priced there
    # freeing:C4 begin -- on the reference multiplication the rotations leaf is priced (`export_v2.aqft_leaf`), cma and the other forms are not
    if document.get(COMPARATOR_KEY) != COMPARATOR_LABEL and leaf.form != "rotations":
    # freeing:C1 end
        raise Refused("format", f"R:leaf-aqft: a {leaf.form} PhaseProduct leaf is not priced beside an approximate-QFT "
                                "driver" + ("" if leaf.form == "cma" else " on the reference multiplication"))
    # freeing:C4 end


def leaf_qualification(document: Any) -> Optional[Dict[str, Any]]:
    """The receipt's `localPhaseLeafQualification` for a compiled document's printed leaf, or None: the compiled
    selection and the rules that price it on the two boards. Re-derived at publication and compared."""
    leaf = compiled_leaf(document)
    if leaf is None or not leaf.printed:
        return None
    # freeing:F2 begin
    from export_v2 import ptp_leaf_overlay
    if ptp_leaf_overlay.is_ptp_document(document):
        return ptp_leaf_overlay.qualification(document)       # priced on the PhaseTripleProduct board alone
    # freeing:F2 end
    from export_v2 import pp_leaf_overlay
    # freeing:SP begin
    if leaf.form == SHELL_LEAF_FORM:
        from export_v2 import signed_product_overlay as pricer
    else:
        pricer = pp_leaf_overlay
    # freeing:SP end
    return {"leaf": leaf.selection(), "form": leaf.form, "paramsSha256": leaf.params_sha256(),
            "pricingRule": pricer.RULE, "ruleSha256": pricer.rule_fingerprint(), "publishable": True}


#: A full-board primitive beside an approximate-QFT driver: both priced primitives are, on either multiplication (Lean's
#: `Shor.OptIn.aqftExclusive` is discharged for every pair); only a selector that names neither is refused here.
PRIMITIVE_AQFT_REFUSAL = ("R:exclusive: submittedAqftDriver beside a submittedPrimitive that is neither catalyticB2 nor "
                          "adaptiveB3: no such primitive is priced; remove one of them")
#: The v1 guard's text, kept byte for byte (the freed-shape corpus records it). Either priced primitive beside a catalytic
#: phase-product step is priced on the reference multiplication (`steps_compose.check_full_board_primitive_beside`, Lean's
#: `Shor.OptIn.catalyticStepPrimitive` being discharged), and every live route calls that composed check; it falls back to
#: this guard only for a selector that names neither priced primitive.
PRIMITIVE_CATALYTIC_STEP_REFUSAL = (
    "R:catalytic-step-primitive: submittedPrimitive is refused together with a catalytic phase-product step "
    "(Shor.OptIn.catalyticStepPrimitive): the primitive re-synthesises the phase-product leaf rotations that the catalytic "
    "step replaces, and the two are not priced together; remove submittedPrimitive, or the catalytic step")
PRIMED_BACKENDS = ("catalytic-b2", "adaptive-b3")


def check_full_board_primitive_beside(document: Any) -> None:
    """A compiled export naming a full-board primitive names nothing it is not priced with. Beside an approximate-QFT driver
    either priced primitive is admitted, on the hybrid (the driver is its cuts) and on the reference multiplication
    (`export_v2.aqft_primitive`, `export_v2.full_board_b3.project_aqft`); a catalytic phase-product step is left to the
    steps composition (`check_full_board_primitive_beside_composed`). A global synthesis method beside it is priced on the
    rotations it does not kick (`full_leaf_overlay.expected_with`). Raises `Refused`."""
    if not isinstance(document, dict) or PRIMITIVE_KEY not in document:
        return
    # freeing:C1 freeing:C5 begin -- beside the hybrid the driver is its cuts; on the reference run each priced primitive
    # has its driver composition
    priced = isinstance(document.get(PRIMITIVE_KEY), dict) and document[PRIMITIVE_KEY].get("backend") in PRIMED_BACKENDS
    if AQFT_KEY in document and document.get(COMPARATOR_KEY) != COMPARATOR_LABEL and not priced:
        raise Refused("format", PRIMITIVE_AQFT_REFUSAL)
    # freeing:C1 freeing:C5 end
    if FULL_RUN_KEY in document:
        selection = document[FULL_RUN_KEY]
        body = selection.get("design") if isinstance(selection, dict) else None
        steps = body.get("phase_product") if isinstance(body, dict) else None
        if isinstance(steps, dict) and any(isinstance(v, dict) and v.get("backend") == "catalytic" for v in steps.values()):
            raise Refused("format", PRIMITIVE_CATALYTIC_STEP_REFUSAL)


# freeing:C3 begin
def check_full_board_primitive_beside_composed(document: Any) -> None:
    """`check_full_board_primitive_beside` with a catalytic step admitted beside catalyticB2 on the reference run
    (`export_v2.steps_compose`, C3); the verifier's and the publisher's call sites use this one."""
    from export_v2 import steps_compose
    return steps_compose.check_full_board_primitive_beside(document)
# freeing:C3 end


def bind_full_board_primitive(printed: Dict[str, Any], lean_source: str) -> Dict[str, Any]:
    """full-board catalyticB2 evidence: the bound selector, the rule that prices it and the source it was compiled from. The price itself is
    `export_v2.full_board_primitive.price_run` on the same document. Raises `Refused`."""
    try:
        from export_v2 import full_board_b3 as fb3, full_board_primitive as fbp
        b3 = fb3.is_b3(printed[PRIMITIVE_KEY])
        primitive = "adaptiveB3" if b3 else fbp.primitive_of(printed[PRIMITIVE_KEY])
    except ValueError as error:
        raise Refused("forshor", str(error)) from error
    if shave_readout(printed):
        from export_v2.canon import sha256_hex
        if not all(isinstance(printed.get(key), dict) for key in ("shave_kick_full_board", "shave_kick")):
            raise Refused("forshor", "R:shave-binding: missing product or full-board kick evidence")
        return {"primitive": primitive, "board": "full", "selection": dict(printed[PRIMITIVE_KEY]),
                "kickSha256": sha256_hex(printed["shave_kick_full_board"]),
                "productSha256": sha256_hex(printed["shave_kick"]),
                "sourceSha256": hashlib.sha256(lean_source.encode("utf-8")).hexdigest()}
    return {"primitive": primitive, "board": "full", "selection": dict(printed[PRIMITIVE_KEY]),
            "pricingRule": fb3.RULE if b3 else fbp.RULE, "ruleSha256": fb3.rule_fingerprint() if b3 else fbp.rule_fingerprint(),
            "sourceSha256": hashlib.sha256(lean_source.encode("utf-8")).hexdigest()}


#: The one top-level key a compiled export names its standalone synthesis primitive in. `rossSelinger` stamps nothing,
#: so an export without this key IS the default -- identical to omission, on every route.
PRIMITIVE_KEY = "submitted_primitive"
#: The standing refusal of a compiled primitive export on the ordinary route, kept byte-identical.
PRIMITIVE_EXPORT_REFUSAL = "compiled primitive synthesis is not admitted by this intake"


#: The leading sentence of the refusal for a comparator selection the source gate does not accept. It is the source gate's
#: own anchor (`policy_source.COMPARATOR_REFUSAL`), so the pre-build and the intake refusal say the same thing.
COMPARATOR_SOURCE_REFUSAL = "submittedComparator is not accepted as written"
#: The top-level keys a compiled export names the comparator selection in (`policy_options.DESIGN_KEYS`). The default
#: `.scratch` and exact CT stamp nothing, so an export without them IS the default -- identical to omission.
COMPARATOR_KEY = "submitted_comparator"
APPROX_CT_KEY = "submitted_hybrid_approx_ct"
SCALED_ROUTE_KEY = "submitted_scaled_catalytic_route"
#: The hybrid's Step 3; the default (`.borrowedHelper`) prints no key, ForShor prints `flag_carry` only.
STEP3_KEY = "submitted_hybrid_step3"
#: Every top-level key the HRS-PP-hybrid adds to a compiled export (the four selections and the `hybrid` block).
HYBRID_EXPORT_KEYS = (COMPARATOR_KEY, APPROX_CT_KEY, SCALED_ROUTE_KEY, STEP3_KEY, "hybrid")
#: `policy_options.COMPARATOR_ROUTE`: the starter pack's export gates refuse a compiled selection in this sentence (the
#: local harness does not price the hybrid; the intake binds it through `export_v2.comparator_overlay`).
from policy_options import COMPARATOR_ROUTE as COMPARATOR_EXPORT_REFUSAL  # noqa: E402
#: The refusal for a compiled comparator selection that is not the one its own source declares.
COMPARATOR_BINDING_MISMATCH = "the compiled comparator selection does not match the submitted Lean file"
#: Why the hybrid is refused on a check run without the readout: the executable prints the hybrid only with
#: `--balanced --readout submitted` (ForShor's `comparatorOptInRefusal`), the build the readout route makes.
COMPARATOR_NEEDS_SUBMITTED_READOUT = ("the HRS-PP-hybrid comparator is compiled with `--balanced --readout submitted`, "
                                      "the readout route's build, and this check was run without the readout")


#: The leading sentence of every refusal to publish a hybrid result (the publisher publishes a qualified hybrid --
#: measured or coherent, any approximate CT, a design and its route at 1e-2 -- and names what it refuses).
COMPARATOR_PUBLICATION_REFUSAL = "this HRS-PP-hybrid comparator result is not published"
#: The causes, each appended to the sentence above.
COMPARATOR_RECEIPT_UNQUALIFIED = ("the receipt carries no localComparatorQualification for the compiled hybrid selection "
                                  "(it was not made by the readout route's hybrid binding)")
COMPARATOR_RECEIPT_MISMATCH = ("the receipt's localComparatorQualification is not the evidence the comparator overlay "
                               "re-derives from the compiled export and the submitted source")


#: The approximate-QFT driver's top-level key (`Shor.AqftDriver.attest`). Omission and the all-exact driver print
#: nothing, so an export without it IS the default.
AQFT_KEY = "submitted_aqft_driver"
AQFT_BINDING_MISMATCH = "the compiled approximate-QFT driver does not match the submitted Lean file"
AQFT_NEEDS_SUBMITTED_READOUT = ("the approximate-QFT driver is compiled with `--balanced --readout submitted`, the readout "
                                "route's build, and this check was run without the readout")
#: The leading sentence of every refusal to publish a driver result (a driver qualified by the readout route
#: is published -- `fullRun.aqft` on the reference multiplication, the hybrid's cuts on the hybrid -- with `archive.aqft`).
AQFT_PUBLICATION_REFUSAL = "this approximate-QFT driver result is not published"
AQFT_RECEIPT_UNQUALIFIED = ("the receipt carries no localAqftQualification for the compiled driver (it was not made by the "
                            "readout route's driver binding)")
AQFT_RECEIPT_MISMATCH = ("the receipt's localAqftQualification is not the driver the intake re-derives from the compiled "
                         "export")


def aqft_declared(source: str) -> bool:
    """Whether the submitted source declares a driver that approximates some role, by the CI source gate's own
    recogniser (`policy_source.check_aqft_selector`). False for omission and for the all-exact driver. Raises
    `Refused` with the gate's message otherwise."""
    sys.path.insert(0, str(HERE.parent))
    from scripts.ci.policy_source import check_aqft_selector, strip_lean_comments
    try:
        return check_aqft_selector(strip_lean_comments(source))
    except ValueError as error:
        raise Refused("format", str(error)) from error


def check_aqft_binding(document: Any, declared: bool) -> None:
    """A compiled driver must be the one the submitted source declares: the export carries `submitted_aqft_driver`
    exactly when the source declares an approximating driver. Raises `Refused`."""
    present = isinstance(document, dict) and AQFT_KEY in document
    if present != declared:
        raise Refused("format", f"{AQFT_BINDING_MISMATCH}: the export "
                                + ("names a driver the file does not declare" if present else
                                   "names no driver although the file declares one"))


def compiled_aqft(printed: Any) -> Optional[Dict[str, Any]]:
    """The driver a compiled document selects, checked by name (`export_v2.aqft_overlay`), or None. On the reference
    multiplication it is the body `pricing.price_views(aqft=...)` prices; on the hybrid its cuts must fold into the
    hybrid's approximate CT (`aqft_overlay.fold_into_hybrid`). Raises `Refused`."""
    if not isinstance(printed, dict) or AQFT_KEY not in printed:
        return None
    from export_v2 import aqft_overlay
    try:
        driver = aqft_overlay.parse_driver(printed[AQFT_KEY])
        check_aqft_beside(printed)
        if printed.get(COMPARATOR_KEY) == COMPARATOR_LABEL:
            aqft_overlay.fold_into_hybrid(printed)
        else:
            aqft_overlay.check_reference(driver)
            if FULL_RUN_KEY in printed:
                # Beside a full-run QFT design on the other families (one division, `aqft_overlay.project`);
                # a design family on a driver role is refused by name (R:aqft-stacked), as ForShor's aqftNotStacked.
                from export_v2 import full_run_design
                # freeing:C4 begin
                # Synthesis methods are priced by `export_v2.aqft_expected` / `aqft_leaf`, not converted as design fields:
                # the split leaves a selection without methods exactly as it was (the default path is unchanged).
                from export_v2.fallback_overlay import split_rotations
                aqft_overlay.design_plan(driver, full_run_design.design_of(split_rotations(full_run_design.selection_of(printed))[0]),
                                         printed.get("submitted_readout") == "semiclassical")
                # freeing:C4 end
    except ValueError as error:
        raise Refused("format", str(error)) from error
    return printed[AQFT_KEY]


def check_aqft_beside(printed: Dict[str, Any]) -> None:
    """The full-run fields a driver is never priced with, refused by ForShor's names: a catalytic phase-product step
    (`R:aqft-catalytic-step`) on either multiplication, and a synthesis method on any site (`R:aqft-synthesis`) beside
    the reference multiplication's driver. Each divides the run's synthesis pool by its own rule, and that driver's
    transforms have their own rotation inventory. On the hybrid the driver is its cuts, carved from the pool once
    (`aqft_overlay.fold_into_hybrid`), so a method there is priced as beside the same cuts declared directly.
    Raises ValueError."""
    if FULL_RUN_KEY not in printed:
        return
    from export_v2 import fallback_overlay, full_run_design
    selection = full_run_design.selection_of(printed)
    body = selection.get("design") if isinstance(selection, dict) else None
    steps = body.get("phase_product") if isinstance(body, dict) else None
    if isinstance(steps, dict) and any(isinstance(v, dict) and v.get("backend") == "catalytic" for v in steps.values()):
        raise ValueError("R:aqft-catalytic-step: an approximate-QFT driver beside a catalytic phase-product step: the "
                         "step and the driver each divide the run's synthesis pool by their own rule, and the two are "
                         "not priced together")
    hybrid = printed.get(COMPARATOR_KEY) == COMPARATOR_LABEL
    # freeing:A2 begin
    _rest, methods = (_hybrid_compose().split_rotations if hybrid else fallback_overlay.split_rotations)(selection, hybrid=hybrid)
    # freeing:A2 end
    # freeing:C4 begin
    if methods and not hybrid:
        # A method on a family a driver role builds names rotations the driver replaced (Lean's aqftSynthesis); a global
        # method, a step method and a method on another family are priced on the driver-patched census.
        from export_v2 import aqft_overlay
        built = {aqft_overlay.ROLE_FAMILY[role] for role in aqft_overlay.parse_driver(printed[AQFT_KEY])}
        if any(site in built and method != fallback_overlay.DEFAULT for site, method in methods.items()):
            raise ValueError(f"R:aqft-synthesis: an approximate-QFT driver beside a synthesis method ({methods}) on a "
                             "family the driver builds: its rotations are the driver's own inventory; a global method, a "
                             "step method or a method on a family the driver does not build is priced")
    # freeing:C4 end


# freeing:C2 begin
def compiled_aqft_composed(printed: Any) -> Optional[Dict[str, Any]]:
    """`compiled_aqft` with the catalytic steps admitted beside the driver (`export_v2.steps_compose`, C2); the call sites of the
    verifier and the publisher use this one, so `compiled_aqft` keeps its outcomes for every caller that wants the old rule."""
    from export_v2 import steps_compose
    # freeing:integration begin
    check_driver_composed(printed)
    # freeing:integration end
    return steps_compose.compiled_aqft(printed)
# freeing:C2 end


# freeing:integration begin
def _coherent_exponent_design_only(document: Dict[str, Any]) -> bool:
    """Whether the full-run selection is exactly the one design the coherent readout took before the freed rows: the `exponent`
    QFT family with its own choice and nothing else (`check_coherent_full_run_export`'s base shape)."""
    selection = document.get(FULL_RUN_KEY)
    body = selection.get("design") if isinstance(selection, dict) else None
    qft = body.get("qft") if isinstance(body, dict) else None
    return (isinstance(selection, dict) and set(selection) == {"schema", "design"} and isinstance(body, dict)
            and set(body) == {"schema", "qft"} and isinstance(qft, dict) and set(qft) == set(COHERENT_DESIGN_FAMILIES)
            and isinstance(qft["exponent"], dict) and "rotation_backend" not in qft["exponent"])


def check_driver_composed(printed: Any) -> None:
    """The pairs of options beside an approximate-QFT driver on the reference multiplication that the publisher's pricing refuses, refused
    HERE by the publisher's own names, so a contributor meets them at verification and never at publication (a driver on the hybrid is
    its cuts, ruled on by `aqft_overlay.fold_into_hybrid` and the hybrid's own checks). Both the verifier and the publisher call this
    through `compiled_aqft_composed`. Raises `Refused`.

    * Beside the COHERENT readout the driver is priced with the full-run QFT families of `coherentOffered`, either primitive
      (catalyticB2, the uniform leaf, or adaptiveB3) and a rotations leaf; a catalytic phase-product step is priced on the
      semiclassical readout only (`R:semiclassical`), and so is a synthesis method beside the driver without a leaf.
    * On the semiclassical reference run either primitive beside a driver is priced with QFT families and synthesis methods
      and catalytic phase-product steps (`export_v2.aqft_primitive`); a method on a family a driver role builds is
      `R:aqft-synthesis`. A rotations leaf is priced with QFT families; beside a catalytic step it is not (`R:leaf-aqft`)."""
    if not isinstance(printed, dict) or AQFT_KEY not in printed or printed.get(COMPARATOR_KEY) == COMPARATOR_LABEL:
        return
    from export_v2 import fallback_overlay, full_run_design, steps_compose
    leaf = printed.get(LEAF_KEY)
    rotations_leaf = isinstance(leaf, dict) and leaf.get("form") == "rotations"
    b2 = PRIMITIVE_KEY in printed
    sel = printed.get(PRIMITIVE_KEY)
    name = {"catalytic-b2": "catalyticB2", "adaptive-b3": "adaptiveB3"}.get(sel.get("backend") if isinstance(sel, dict) else None,
                                                                          "the primitive")
    try:
        if FULL_RUN_KEY not in printed:
            return
        steps = bool(steps_compose._document_steps(printed))
        if printed.get("submitted_readout") != "semiclassical":
            if _coherent_exponent_design_only(printed):
                return
            selection = full_run_design.selection_of(printed)
            _rest, methods = fallback_overlay.split_rotations(selection)
            if steps or (methods and not rotations_leaf):
                raise ValueError("R:semiclassical: an approximate-QFT driver on the reference multiplication is priced beside the "
                                 "coherent readout with QFT families, a primitive or a rotations leaf, and the full-run design names "
                                 "a catalytic step or a synthesis method; declare the semiclassical readout for them")
            return
        if not (b2 or rotations_leaf):
            return
        if rotations_leaf and steps:
            raise ValueError("R:leaf-aqft: a rotations leaf beside a driver and a catalytic phase-product step is not priced")
    except ValueError as error:
        raise Refused("format", str(error)) from error
# freeing:integration end


def aqft_folded(printed: Any) -> Any:
    """The document the hybrid route binds: with a driver on the hybrid, its cuts restated in the approximate CT."""
    if isinstance(printed, dict) and AQFT_KEY in printed and printed.get(COMPARATOR_KEY) == COMPARATOR_LABEL:
        from export_v2 import aqft_overlay
        try:
            return aqft_overlay.fold_into_hybrid(printed)
        except ValueError as error:
            raise Refused("format", str(error)) from error
    return printed


#: The bit-sliced adder (`scripts/ci/policy_source.SLICED_ADD_NAME`): an INERT, lexically recognised declaration in
#: `Policy.lean` that Lean elaborates and ForShor ignores, so no compiled export carries it and the source is its only
#: evidence. It is read from the VERIFIED source (`v["leanSource"]`) at verification and again at publication, and bound
#: by the source's sha256 (`localSlicedAddQualification`, then the panels' `slicedAdd` annotation). Omitted, every
#: request, key, archive record and price is exactly what it was before the option existed.
SLICED_KEY = "localSlicedAddQualification"
SLICED_PUBLICATION_REFUSAL = "this bit-sliced adder result is not published"
SLICED_RECEIPT_MISMATCH = ("the receipt's localSlicedAddQualification is not the declaration the intake re-derives from the "
                           "verified Lean source (it must be present exactly when the file declares `def slicedAdd : Bool := true`, "
                           "and name that file's sha256)")


def sliced_declared(source: str) -> bool:
    """Whether the submitted source declares the bit-sliced adder in its one shipped form, by the CI source gate's own
    recogniser (`policy_source.check_sliced_selector`), with no refused option beside it. False when the name is not
    mentioned. Raises `Refused` with the gate's message (`R:sliced-*`) otherwise."""
    sys.path.insert(0, str(HERE.parent))
    from scripts.ci.policy_source import check_sliced_selector, strip_lean_comments
    try:
        return check_sliced_selector(strip_lean_comments(source))
    except ValueError as error:
        raise Refused("format", str(error)) from error


def sliced_binding(source: str) -> Optional[Dict[str, Any]]:
    """`{"declaration": "slicedAdd", "sourceSha256": <sha256 of the source>}` when `source` declares the bit-sliced adder,
    else None. This dict is the receipt's `localSlicedAddQualification` and the `sliced=` argument of
    `pricing.price_views`; the source's own hash, so the declaration is bound to exactly the file that was verified."""
    if not sliced_declared(source):
        return None
    return {"declaration": "slicedAdd", "sourceSha256": hashlib.sha256(source.encode("utf-8")).hexdigest()}


def check_sliced_beside(printed: Any) -> None:
    """What a compiled export may not carry beside a bit-sliced adder, by the same `R:sliced-*` ids the source gate uses: the
    hybrid's keys, a driver, a primitive, a leaf other than rotations / uniform / cma, a synthesis method on any site and a
    catalytic phase-product step. Defence in
    depth after the lexical gate (a declaration that passed it cannot compile to one of these unless the two disagree).
    Raises `Refused`."""
    if not isinstance(printed, dict):
        return
    sys.path.insert(0, str(HERE.parent))
    from scripts.ci.policy_source import SLICED_BESIDE

    def refuse(key):
        raise Refused("format", f"R:sliced-{key}: a sliced adder is not priced beside {SLICED_BESIDE[key]}; the compiled "
                                "export carries one")
    from export_v2.sliced_v2 import leaf_priced
    if LEAF_KEY in printed and not leaf_priced(printed[LEAF_KEY]):          # a rotations or cma leaf is priced under the option
        refuse("leaf")
    # freeing:D1 begin
    # (the hybrid's export keys are priced under the option)
    # freeing:D1 end
    # freeing:D2 begin
    # (an approximate-QFT driver is priced under the option)
    # freeing:D2 end
    if PRIMITIVE_KEY in printed:
        # freeing:D5 begin
        selection = printed.get(PRIMITIVE_KEY, {})
        if not (selection.get("scope") == "pp" and selection.get("backend") in ("catalytic-b2", "adaptive-b3")):
            refuse("full-primitive" if selection.get("scope") == "pp" else "primitive")
        # freeing:D5 end
    if FULL_RUN_KEY in printed:
        from export_v2 import full_run_design
        selection = full_run_design.selection_of(printed)
        body = selection.get("design") if isinstance(selection, dict) else None
        steps = body.get("phase_product") if isinstance(body, dict) else None
        if isinstance(steps, dict) and any(isinstance(v, dict) and v.get("backend") == "catalytic" for v in steps.values()):
            refuse("phase-step")
        if fallback_rotations(printed)[1]:
            refuse("synthesis")


# shave begin
#: The ancilla-free PhaseProduct (`def submittedOverflow : Shor.OverflowMode := .shave`, `scripts/ci/policy_source.OVERFLOW_NAME`):
#: SEMANTIC, unlike `slicedAdd` -- ForShor lowers through `ofPolicyShaved` and prints `submitted_overflow`
#: (`export_v2.shave_provider.OVERFLOW_KEY`), so the source and the compiled document must agree (`check_overflow_binding`). The
#: route is refused by name (`R:shave-pending`) until the verifier pin ships the lowerer (`policy_source.SHAVE_OFFERED`).
SHAVE_PUBLICATION_REFUSAL = "this ancilla-free PhaseProduct result is not published"


def overflow_declared(source: str) -> Optional[str]:
    """`"shave"` when the submitted source selects the ancilla-free PhaseProduct, by the CI source gate's own recogniser
    (`policy_source.check_overflow_selector`); None for omission and the explicit default `.grow`. Raises `Refused` with the
    gate's message (`R:shave-*`) otherwise."""
    sys.path.insert(0, str(HERE.parent))
    from scripts.ci.policy_source import check_overflow_selector, strip_lean_comments
    try:
        return check_overflow_selector(strip_lean_comments(source))
    except ValueError as error:
        raise Refused("format", str(error)) from error


def check_overflow_binding(printed: Any, declared: Optional[str]) -> None:
    """The compiled document's overflow record (`submitted_overflow`) is the source's declaration: present with mode `shave`
    exactly when the source declares `.shave`, absent (or `.grow`) otherwise. Defence in depth after the lexical gate.
    Raises `Refused`."""
    from export_v2.shave_provider import overflow_of
    try:
        compiled = overflow_of(printed)
    except ValueError as error:
        raise Refused("forshor", f"R:shave-binding: {error}") from error
    if compiled != declared:
        raise Refused("forshor", f"R:shave-binding: the compiled document selects overflow mode {compiled or 'grow'!r} and the "
                                 f"source declares {declared or 'grow'!r}")


#: The board's top call, which a `.shave` document's `shave_ir` must cover in both flavours (ForShor prints it at `boardWidth`).
SHAVE_ROOTS = ((False, 2048, 2048), (True, 2048, 2048))
#: The PhaseTripleProduct board's top call width (ForShor prints `shave_ptp_ir` at three 2048-bit operands).
SHAVE_PTP_N = 2048
#: The widths a `forshor.shave/v2` document's dispatchers are instantiated at by the engine's interpreter (`shave_ir`).
SHAVE_V2_SAMPLES = ((12, 12), (45, 45), (60, 47))


def shave_document(eng, doc: Any, kind: str, source: Optional[str] = None):
    """A compiled `.shave` document checked against the price (`export_v2.shave_ir.agreement`): the provider of its policy with
    the agreement record on it (`provider.ir_agreement`, the receipt's `forshorShave`). The document must carry the policy it
    was printed for (`bands`, ForShor's spelling) and its `shave_ir`; every disagreement refuses (`R:shave-ir`). The
    PhaseTripleProduct board's document (ForShor's PTP printing, in progress) is checked the same way against
    `ShavedPTPProvider`'s census rows. Raises `Refused`."""
    from export_v2 import shave_ir, shave_provider
    if not isinstance(doc, dict) or not isinstance(doc.get("bands"), list):
        raise Refused("forshor", "R:shave-ir: the ancilla-free document names no policy bands; it is not priced")
    try:
        if kind == "ptp":
            provider = shave_provider.ShavedPTPProvider(policy_from_ptp_document(eng, doc))
            roots = None
        else:
            provider = shave_provider.ShavedProvider(policy_from_shave_document(eng, doc))
            roots = SHAVE_ROOTS
        sliced = sliced_binding(source) if isinstance(source, str) else None
        provider.canonicalised.update(shave_provider.canonicalise(doc, sliced=sliced))
        if kind != "ptp":
            bind_shave_hybrid_options(provider, doc, source)
            bind_shave_route(provider, doc, source)
        if kind == "ptp":
            printed = shave_ir.PTP_DOCUMENT_SCHEMA in (doc.get("schema"), doc.get("policy_schema"))
            provider.ir_agreement = (shave_ir.ptp_agreement_printed(doc, provider, n=SHAVE_PTP_N) if printed
                                     else shave_ir.ptp_agreement(doc, provider))
            if "shave_kick" in doc:
                # lane B (B-PTP): the kick-form PTP's printed census is this route's own (`shave_kick.ptp_census`)
                from export_v2 import shave_kick
                backend = (doc.get(PRIMITIVE_KEY) or {}).get("backend") if isinstance(doc.get(PRIMITIVE_KEY), dict) else None
                form = shave_kick.form_of(backend) if backend else None
                if form is None:
                    raise ValueError("the PhaseTripleProduct document prints a shave_kick block and names no kick-form primitive")
                provider.ir_agreement = {**(provider.ir_agreement or {}), "kick": shave_kick.check_ptp_document(
                    doc["shave_kick"], provider.tbands, provider.pbands, provider.n, form[0])}
        else:
            provider.ir_agreement = shave_ir.check(doc, provider, roots=roots, samples=SHAVE_V2_SAMPLES)
            from export_v2.canon import sha256_hex
            provider.full_ir_digest = sha256_hex(doc["shave_ir"])
            # lane Q's kick / banded quotient labels and K4's kick blocks (lane K, `KickDoc.attestKick`): the printed figures
            # are held to the price at pricing (`shave_view`; `shave_kick_scoped.check_pp_document` / `check_full_document`)
            provider.ir_agreement = {**provider.ir_agreement, **kick_documents(doc)}
            # the document's own design (`AFSym.qubitLabel`): the AF hybrid's prices `ShavedProvider.hybrid`
            label = doc.get("qubit_label") or {}
            theorem = label.get("theorem")
            # A kick label keeps the underlying circuit in theorem_plain. This selects the comparator
            # only; full_circuit_check validates the original label and certificate at pricing.
            if (doc.get("shave_kick_full_board") and
                    (theorem in shave_ir.KICK_PEAK_PILOT_NAMES or theorem == shave_ir.LABEL_NONE)):
                theorem = label.get("theorem_plain")
            if shave_ir.LABEL_CIRCUITS.get(theorem, ("scratch",))[0] == "hybrid":
                provider.comparator = "hybrid"
    except shave_ir.ShaveIRMismatch as error:
        raise Refused("forshor", str(error)) from error
    except (ValueError, KeyError, TypeError) as error:
        raise Refused("forshor", f"R:shave-ir: {error}") from error
    return provider


def kick_documents(doc: Dict[str, Any]) -> Dict[str, Any]:
    """The kick blocks a `.shave` document prints, as the agreement records them for pricing: lane Q's kick / banded
    quotient labels (`quotientKickDocument`, a `*quotient*` full board) or lane K's blocks (`kickDocument`), or {}."""
    kick_full = doc.get("shave_kick_full_board")
    if isinstance(kick_full, dict) and "quotient" in str(kick_full.get("board", "")):
        label = doc.get("qubit_label")
        if label is None and isinstance(doc.get("full_board"), dict):
            label = doc["full_board"].get("qubit_label")         # a tree prints its label on `full_board` (lane Q, Q15)
        documents = {"quotientKickDocument": {"qubit_label": label, "shave_kick_full_board": kick_full}}
        # The standalone product retains its own controlled-product census and certificate;
        # the quotient full-board block covers neither of them.
        if isinstance(doc.get("shave_kick"), dict):
            documents["kickDocument"] = {"shave_kick": doc["shave_kick"]}
        return documents
    if isinstance(kick_full, dict) or isinstance(doc.get("shave_kick"), dict):
        return {"kickDocument": {k: doc[k] for k in ("shave_kick", "shave_kick_full_board") if isinstance(doc.get(k), dict)}}
    return {}


def bind_shave_route(provider, doc: Dict[str, Any], source: Optional[str]) -> None:
    """COMPAT #24: the a = -M route a `.shave` document declares (`submitted_scaled_catalytic_route`, absent = A), on its
    provider (`provider.scaled_route`); a route B is held to the hybrid's kick block (`KickDoc.attestRoute`:
    `shave_kick_full_board.scaled_route`) at pricing. The source declares it exactly when the document prints it
    (`R:shave-binding`). Raises `Refused`."""
    route = doc.get(SCALED_ROUTE_KEY, DEFAULT_SCALED_ROUTE) if isinstance(doc, dict) else DEFAULT_SCALED_ROUTE
    if SCALED_ROUTE_KEY in (doc if isinstance(doc, dict) else {}) and route not in SCALED_ROUTES[1:]:
        raise Refused("forshor", f"R:shave-hybrid: {SCALED_ROUTE_KEY} is {route!r}; ForShor prints one of "
                                 f"{list(SCALED_ROUTES[1:])} (route A prints no key)")
    provider.scaled_route = route
    if getattr(provider, "hybrid_cuts", None) and (doc.get("shave_kick_full_board") or doc.get("qft_band")):
        from export_v2 import shave_cut_design
        provider.cut_selection = shave_cut_design.selection(doc)
        provider.cut_band_record = doc.get("qft_band", (doc.get("full_board") or {}).get("qft_band"))
        driver = doc.get(AQFT_KEY) or {}
        provider.cut_driver_roles = tuple(f for role, f in (("work", "work"), ("dataCarry", "data")) if role in driver)
    if isinstance(source, str):
        sys.path.insert(0, str(HERE.parent))
        from scripts.ci.policy_source import hybrid_selectors, strip_lean_comments
        declared = "submittedScaledCatalyticRoute" in set(hybrid_selectors(strip_lean_comments(source))[1])
        if declared != (route != DEFAULT_SCALED_ROUTE):
            raise Refused("forshor", f"R:shave-binding: the source {'declares' if declared else 'does not declare'} "
                                     f"submittedScaledCatalyticRoute, and the ancilla-free document "
                                     f"{'prints' if route != DEFAULT_SCALED_ROUTE else 'does not print'} it")


def bind_shave_hybrid_options(provider, block: Dict[str, Any], source: Optional[str], *, tree_doc=None) -> None:
    """The AF hybrid's options a `.shave` document (or a tree's `full_board`) prints, on its provider before the agreement is
    checked (lane B: `submitted_hybrid_step3` = flag_carry, `submitted_hybrid_approx_ct` with its `cut_ledger`); the source
    declares each exactly when the document prints it (`R:shave-binding`). Raises `Refused`."""
    from export_v2 import hybrid_census as hc
    step3_key, cuts_key = hc.STEP3_KEY, hc.APPROX_CT_KEY
    # PREAUDIT B1: a printed driver is the hybrid's (its cuts) only beside the hybrid; beside the scratch comparator it is
    # J5's (COMPAT #18, `shave_aqft_driver`: bound to its `aqft_driver` record at pricing), and sets no hybrid option here
    on_hybrid = block.get(COMPARATOR_KEY) == COMPARATOR_LABEL or step3_key in block or cuts_key in block
    if AQFT_KEY in block and not on_hybrid:
        options = {"submittedAqftDriver": True}
    elif step3_key not in block and cuts_key not in block and AQFT_KEY not in block:
        options = {}
    else:
        try:
            # lanes/D1tree/DriverMerge.md: the EFFECTIVE cut record is the printed `cut_ledger.declaration` (Lean routes
            # `AqftDriver.mergeInto c.aqft (canon c.approxCT)` into the cut templates); `submitted_hybrid_approx_ct` may
            # carry the declared members only (`attestSelectionsWith`), and the driver's provenance is
            # `submitted_aqft_driver`. The shave_ir agreement is then held against the effective record.
            declared = block.get(cuts_key)
            driver = block.get(AQFT_KEY)
            ledger = block.get("cut_ledger")
            cuts = ledger.get("declaration") if isinstance(ledger, dict) else None
            from export_v2 import shave_cut_design
            provider.original_work_cuts = shave_cut_design.original_work_cuts(tree_doc or block, cuts)
            if (declared is not None or driver is not None) and not isinstance(cuts, dict):
                raise ValueError(f"the document prints no cut_ledger declaration for its cuts ({ledger!r})")
            if declared is not None and any(cuts.get(k) != v for k, v in declared.items() if k != "schema"):
                raise ValueError(f"the document's cut_ledger declaration {cuts!r} does not carry its {cuts_key} {declared!r}")
            if driver is not None:
                # lane B3: the driver beside the hybrid is printed merged into the cuts (`AqftDriver.mergeInto`)
                from export_v2 import aqft_overlay
                folded = aqft_overlay.hybrid_cuts(aqft_overlay.parse_driver(driver))
                if any(cuts.get(k) != v for k, v in folded.items()):
                    raise ValueError(f"the document's cut_ledger declaration does not carry its driver's cuts {folded!r}")
            elif provider.original_work_cuts is None and declared is not None and {k: v for k, v in cuts.items() if k != "schema"} != \
                    {k: v for k, v in declared.items() if k != "schema"}:
                raise ValueError(f"the document's cut_ledger declaration {cuts!r} is not its {cuts_key} {declared!r}")
            # a merge that leaves no effective cut is the ordinary (flag-only or plain) branch: `set_hybrid` drops it
            provider.set_hybrid(step3=hc.step3_of(block), cuts=cuts)
            # the cuts came from a driver (lane B3's merge): a distinct printed configuration for the #17h certificates
            provider.hybrid_driver = driver is not None
        except ValueError as error:
            raise Refused("forshor", f"R:shave-hybrid: {error}") from error
        declared_ct = provider.original_work_cuts.any if provider.original_work_cuts is not None else cuts_key in block
        options = {"submittedHybridStep3": step3_key in block, "submittedHybridApproxCT": declared_ct,
                   "submittedAqftDriver": AQFT_KEY in block}
    if isinstance(source, str):
        sys.path.insert(0, str(HERE.parent))
        from scripts.ci.policy_source import hybrid_selectors, strip_lean_comments
        from scripts.ci.policy_source import check_aqft_selector
        text = strip_lean_comments(source)
        declared = set(hybrid_selectors(text)[1])
        try:
            if check_aqft_selector(text):
                declared.add("submittedAqftDriver")
        except ValueError as error:
            raise Refused("forshor", f"R:shave-binding: {error}") from error
        if "submittedAqftDriver" in declared and options.get("submittedHybridApproxCT"):
            declared.add("submittedHybridApproxCT")            # the driver is printed as cuts
        for name in ("submittedHybridStep3", "submittedHybridApproxCT", "submittedAqftDriver"):
            if (name in declared) != bool(options.get(name)):
                raise Refused("forshor", f"R:shave-binding: the source {'declares' if name in declared else 'does not declare'} "
                                         f"{name}, and the ancilla-free document {'prints' if options.get(name) else 'does not print'} it")


def shave_tree_document(doc: Any, raw: Any):
    """A tree's `.shave` document (`forshor.shave-tree/v1`) checked against the tree law (`export_v2.shave_ir.tree_agreement`):
    the `ShavedTreeProvider` of the tree record `raw` (`tree_route`: bands with points and ops, the flattened tree) with the
    agreement on it. ForShor's document does not print the record itself, so the caller supplies the one its tree route
    verified; without one the document is not priced (`R:shave-tree-record`). Raises `Refused`."""
    from export_v2 import shave_ir, shave_provider
    if not isinstance(raw, dict) or "tree" not in raw or "bands" not in raw:
        raise Refused("forshor", "R:shave-tree-record: the tree's ancilla-free document prints no tree record (bands and "
                                 "tree), so its circuit cannot be bound to a submission; it is not priced")
    try:
        provider = shave_provider.ShavedTreeProvider.of_raw(raw)
        if isinstance(doc, dict) and isinstance(doc.get("full_board"), dict):
            bind_shave_hybrid_options(provider, doc["full_board"], None, tree_doc=doc)
            if provider.hybrid_cuts and doc.get("shave_kick_full_board"):
                # The outer tree selection is pre-merge; its effective slots must be the inner circuit's.
                effective = (provider.original_work_cuts or provider.hybrid_cuts).to_json()
                outer = doc if doc.get(APPROX_CT_KEY) == effective else aqft_folded(doc)
                if (doc.get(AQFT_KEY) != doc["full_board"].get(AQFT_KEY)
                        or outer.get(APPROX_CT_KEY) != effective
                        or doc.get(STEP3_KEY) != doc["full_board"].get(STEP3_KEY)):
                    raise ValueError("the tree's declarations disagree with its effective cut hybrid")
        bind_shave_route(provider, doc, None)
        provider.ir_agreement = shave_ir.tree_agreement(doc, provider, samples=SHAVE_V2_SAMPLES)
        from export_v2.canon import sha256_hex
        from tree_route.verify import shave_palette_binding
        provider.tree_ir_digest = shave_palette_binding(doc)
        provider.full_ir_digest = sha256_hex((doc.get("full_board") or {}).get("shave_ir"))
        if (provider.ir_agreement.get("fullBoard") or {}).get("comparator") == "hybrid":
            provider.comparator = "hybrid"
        provider.ir_agreement = {**provider.ir_agreement, **kick_documents(doc)}
    except shave_ir.ShaveIRMismatch as error:
        raise Refused("forshor", f"R:shave-ir: {error}") from error
    except ValueError as error:
        raise Refused("forshor", str(error)) from error
    return provider


def shave_provider_of(P, printed: Any, source: Optional[str]):
    """The ancilla-free provider of a verified band policy whose document selects `.shave`, with what it canonicalises (the
    scratch negation from the document, the bit-sliced adder from the source), or None for a grow document. The caller then
    prices with neither declaration (`request.check_shave_request`). Raises `Refused`."""
    from export_v2 import shave_provider
    try:
        if shave_provider.overflow_of(printed) is None:
            return None
        sliced = sliced_binding(source) if isinstance(source, str) else None
        return shave_provider.ShavedProvider(P, canonicalised=shave_provider.canonicalise(printed, sliced=sliced))
    except ValueError as error:
        raise Refused("forshor", str(error)) from error
# shave end


def comparator_declared(source: str) -> bool:
    """Whether the submitted source selects the HRS-PP-hybrid comparator in its
    shipped form, by the CI source gate's own recogniser (`policy_source.check_comparator_selector`), on every route.
    False for omission and for the explicit default (`_without_default_selectors` consumes it first, so it is priced
    exactly as writing nothing is). Any other comparator form is refused with the gate's own message, so the pre-build
    and the intake refusal name the same line and the same cause. Raises `Refused`."""
    residual = _without_default_selectors(source)
    if not re.search(r"(?<![\w'])(?:submittedComparator|submittedHybridApproxCT|submittedScaledCatalyticRoute)(?![\w'])", residual):
        return False
    sys.path.insert(0, str(HERE.parent))
    from scripts.ci.policy_source import check_comparator_selector, strip_lean_comments
    try:
        return check_comparator_selector(strip_lean_comments(source))
    except ValueError as error:
        raise Refused("format", str(error)) from error


def check_comparator_binding(document: Any, declared: bool) -> None:
    """A compiled comparator selection must be the one the submitted source
    declares. Without the hybrid, any hybrid key is refused on PRESENCE (a selection is never read as the default);
    with it, the export must name it. What the selection holds is bound by `bind_comparator`. Raises `Refused`."""
    present = [k for k in HYBRID_EXPORT_KEYS if isinstance(document, dict) and k in document]
    if not declared and present:
        raise Refused("format", f"{COMPARATOR_BINDING_MISMATCH}: the export carries {', '.join(present)} and the file "
                                "declares no HRS-PP-hybrid comparator")
    if declared and not (isinstance(document, dict) and COMPARATOR_KEY in document):
        raise Refused("format", f"{COMPARATOR_BINDING_MISMATCH}: the file declares the HRS-PP-hybrid comparator and the "
                                "export names none")


def without_aqft(document: Any) -> Any:
    """The compiled document without the driver's key, for the export gates that predate it; the key itself is
    bound by `check_aqft_binding` and `compiled_aqft`. A document without it is returned as is."""
    if not isinstance(document, dict) or "submitted_aqft_driver" not in document:
        return document
    return {k: v for k, v in document.items() if k != "submitted_aqft_driver"}


def without_comparator(document: Any) -> Any:
    """The compiled document without the hybrid's keys: what the ordinary export gates (`policy_options`) rule on once the
    hybrid selection itself is bound by `bind_comparator`. Every other key -- the reference `ir`, the readout, the
    bands, `submitted_full_run` -- is the document as printed."""
    if not isinstance(document, dict):
        return document
    return {k: v for k, v in document.items() if k not in HYBRID_EXPORT_KEYS}


#: The design pass-through to the hybrid overlay, on the readout route (`comparator_declared`,
#: `check_comparator_binding`, then `bind_comparator`). The keys and values are the ones ForShor prints (`Framework/ComparatorChoice.lean`,
#: `FullRunDesign.json`, `Extensions/HRSHybrid/Block.lean`).
COMPARATOR_LABEL = "HRS-PP-hybrid"
APPROX_CT_SCHEMA = "forshor.hybrid-approx-ct/v2"
#: Each approximate-CT slot and the QFT family whose transforms it cuts. `t1`/`t5`/`t2` take either Lean-proved cut;
#: the comparator's a = 1 members take the truncated CT only, and the a = -M member has no slot (exact only).
APPROX_CT_SLOTS = {"t1": "work", "t5": "work", "t2": "data",
                   "wide": "comparator", "carry": "comparator", "accum": "comparator", "low": "comparator"}
APPROX_CT_CUTS = {"work": ("truncated", "leading_bit", "classic"), "data": ("truncated", "leading_bit", "classic"),
                  "comparator": ("truncated",)}
#: The catalytic a = -M routes, as printed; `A` is the default and is never printed.
SCALED_ROUTES = ("A", "B-Y", "B-ext", "B-pp")
DEFAULT_SCALED_ROUTE = "A"
HYBRID_BLOCK_KEY = "hybrid"
#: The record of the lowerer a tree's hybrid theorems are read at (`hybrid_census.LOWERER_KEY`). ForShor prints it for a
#: tree only: a band policy's theorems are read at the policy itself, so its block carrying one is refused.
HYBRID_LOWERER_KEY = "lowerer"
HYBRID_LOWERER_REFUSAL = ("R:hybrid-lowerer: a band policy's hybrid block carries no lowerer record: its theorems are read "
                          "at the policy itself, and the record is a tree's")
HYBRID_BLOCK_SCHEMA = "forshor.hybrid/v1"
#: The QFT families a hybrid design may carry (`scratch`: the hybrid has no scratch register; `exponent`: designs are
#: semiclassical-only). Lean refuses the others at build time; this binding refuses them again, by name, fail-closed.
HYBRID_DESIGN_FAMILIES = ("data", "work", "comparator")
COMPARATOR_BINDING_REFUSAL = "the compiled comparator selection cannot be bound"


def _comparator_binding_refused(why: str) -> Refused:
    return Refused("format", f"{COMPARATOR_BINDING_REFUSAL}: {why}")


def _approx_ct_of(value: Any) -> Optional[Dict[str, Dict[str, Any]]]:
    """The approximate CT as `{slot: {"cut", "t"}}` (only the cut slots), from its compiled `forshor.hybrid-approx-ct/v2`
    object. Raises `Refused` by name for anything ForShor does not print."""
    if not isinstance(value, dict) or value.get("schema") != APPROX_CT_SCHEMA:
        raise _comparator_binding_refused(f"{APPROX_CT_KEY} is not a {APPROX_CT_SCHEMA} object: {value!r}")
    slots = {k: v for k, v in value.items() if k != "schema"}
    if (unknown := sorted(set(slots) - set(APPROX_CT_SLOTS))):
        raise _comparator_binding_refused(f"{APPROX_CT_KEY} names unknown slots {unknown} (known: {list(APPROX_CT_SLOTS)}; "
                                          "the a = -M member has no slot, it is exact only)")
    if not slots:
        raise _comparator_binding_refused(f"{APPROX_CT_KEY} cuts nothing; ForShor prints no key for exact CT")
    out = {}
    for slot, cut in slots.items():
        family = APPROX_CT_SLOTS[slot]
        if not isinstance(cut, dict) or set(cut) != {"cut", "t"} or cut["cut"] not in APPROX_CT_CUTS[family] \
                or type(cut["t"]) is not int or cut["t"] < 0:
            raise _comparator_binding_refused(
                f"{APPROX_CT_KEY}.{slot} must be {{\"cut\": one of {list(APPROX_CT_CUTS[family])}, \"t\": a non-negative "
                f"integer}}: {cut!r}")
        out[slot] = {"cut": cut["cut"], "t": cut["t"]}
    return out


def _qft_choice_of(family: str, choice: Any) -> Dict[str, Any]:
    """One family's compiled `QftChoice` (`FullRunDesign.json`), checked for shape only: the band and catalytic
    semantics are the overlay's."""
    ok = isinstance(choice, dict) and choice.get("backend") in ("ross_selinger", "catalytic") and (
        (choice.get("target") == "exact" and set(choice) == {"backend", "target"})
        or (choice.get("target") == "approximate" and set(choice) == {"backend", "target", "max_error"}
            and isinstance(choice.get("max_error"), str)))
    if not ok:
        raise _comparator_binding_refused(f"the design's `{family}` family is not a QFT choice ForShor prints: {choice!r}")
    return dict(choice)


def _hybrid_design_of(printed: Dict[str, Any]) -> Optional[Dict[str, Dict[str, Any]]]:
    """The hybrid design's QFT families `{family: choice}` from `submitted_full_run`, or None when the document names no
    selection (the reference design). A qualified profile is refused: none is offered with the hybrid. Beside the
    coherent readout the `exponent` family alone is offered (`check_coherent_full_run_export`)."""
    if coherent_full_run(printed):
        # freeing:G1h begin -- beside the coherent hybrid the exponent family WITH other families (hybrid_compose)
        wide = _hybrid_compose().coherent_wide_families(printed, _qft_choice_of, _comparator_binding_refused)
        if wide is not None:
            return wide
        # freeing:G1h end
        check_coherent_full_run_export(printed)
        # freeing:G1 begin
        body = printed[FULL_RUN_KEY]["design"]
        if "phase_product" in body:
            raise _comparator_binding_refused("a catalytic phase-product step beside the hybrid names Step 4's product, which "
                                              "the hybrid removes; the hybrid takes QFT families only")
        return {family: _qft_choice_of(family, {k: v for k, v in choice.items() if k != "rotation_backend"})
                for family, choice in body.get("qft", {}).items() if set(choice) - {"rotation_backend"}}
        # freeing:G1 end
    if FULL_RUN_KEY not in printed:
        return None
    selection = printed[FULL_RUN_KEY]
    if not isinstance(selection, dict) or selection.get("schema") != "forshor.full-run-selection/v1":
        raise _comparator_binding_refused(f"{FULL_RUN_KEY} is not a forshor.full-run-selection/v1 object: {selection!r}")
    if "profile" in selection:
        raise _comparator_binding_refused(f"the hybrid takes no qualified full-run profile (`{selection['profile']}` sets a "
                                          "multiplier topology or a phase step); declare a design body on the reference topology")
    body = selection.get("design")
    if set(selection) != {"schema", "design"} or not isinstance(body, dict) \
            or body.get("schema") != "forshor.design-local/v1" or set(body) != {"schema", "qft"} \
            or not isinstance(body.get("qft"), dict) or not body["qft"]:
        raise _comparator_binding_refused(f"{FULL_RUN_KEY} does not carry a forshor.design-local/v1 body with QFT "
                                          f"families only: {selection!r}")
    if (other := sorted(set(body["qft"]) - set(HYBRID_DESIGN_FAMILIES))):
        raise _comparator_binding_refused(f"the hybrid design names the families {other}, and it takes only "
                                          f"{list(HYBRID_DESIGN_FAMILIES)} (it has no scratch register, and the exponent "
                                          "register is replaced by the readout)")
    return {family: _qft_choice_of(family, choice) for family, choice in body["qft"].items()}


def _hybrid_compose():
    from export_v2 import hybrid_compose           # freeing:HC
    return hybrid_compose


def compiled_comparator(printed: Any) -> Optional[Dict[str, Any]]:
    """What a compiled document selects on the comparator axis, as the binding `bind_comparator` hands to the hybrid
    overlay; None for the default (no `submitted_comparator` key: the scratch comparator, priced exactly as before).

    The binding is `{"comparator", "readout", "approx_ct", "scaled_route", "design", "hybrid"}`:
      * `comparator`: `"HRS-PP-hybrid"`;
      * `readout`: `submitted_readout` (`"coherent"` or `"semiclassical"`; the hybrid route is `--readout submitted`);
      * `approx_ct`: `{slot: {"cut": "truncated" | "leading_bit" | "classic", "t": int}}` for the cut slots (the driver's
        `classic` on the work/data slots only, `t` its order cutoff), or None (exact CT);
      * `scaled_route`: `"A"` (absent key) or `"B-Y"` / `"B-ext"` / `"B-pp"`;
      * `step3`: `"flag_carry"`, present only when the export prints `submitted_hybrid_step3` (absent: the
        hybrid as built, and the binding has no `step3` key, exactly as before the flag-carry Step 3);
      * `design`: `{family: QftChoice}` over `data`/`work`/`comparator` from `submitted_full_run`, or None (reference);
        the `comparator` family passes through here, untouched, for the overlay;
      * `hybrid`: the `forshor.hybrid/v1` block, as printed.
    Lean decides validity at build time (`Shor.OptIn`); this re-checks, fail-closed and by name, only what decides
    WHICH overlay inputs are bound: the keys, their shapes, a route without a catalytic comparator family, an approximate
    target on the comparator family (it would approximate the a = -M member), and a cut family with a non-default
    QftChoice (two constructions of one family; across families they combine). Raises `Refused`."""
    if not isinstance(printed, dict):
        return None
    if COMPARATOR_KEY not in printed:
        if (stray := [k for k in (APPROX_CT_KEY, SCALED_ROUTE_KEY, STEP3_KEY, HYBRID_BLOCK_KEY) if k in printed]):
            raise _comparator_binding_refused(f"the export carries {', '.join(stray)} without {COMPARATOR_KEY}; they are "
                                              "printed only with the HRS-PP-hybrid comparator")
        return None
    if printed[COMPARATOR_KEY] != COMPARATOR_LABEL:
        raise _comparator_binding_refused(f"{COMPARATOR_KEY} is {printed[COMPARATOR_KEY]!r}; the only non-default comparator "
                                          f"is {COMPARATOR_LABEL!r} (the scratch comparator prints no key)")
    readout = printed.get("submitted_readout")
    if readout not in ("coherent", "semiclassical"):
        raise _comparator_binding_refused(f"the hybrid is exported with `--readout submitted`, and submitted_readout is {readout!r}")
    block = printed.get(HYBRID_BLOCK_KEY)
    if shave_readout(printed):
        if HYBRID_BLOCK_KEY in printed:
            raise _comparator_binding_refused("an ancilla-free comparator cannot carry a grow-mode hybrid block")
    elif not isinstance(block, dict) or block.get("schema") != HYBRID_BLOCK_SCHEMA:
        raise _comparator_binding_refused(f"the export carries no {HYBRID_BLOCK_SCHEMA} `{HYBRID_BLOCK_KEY}` block")
    approx_ct = _approx_ct_of(printed[APPROX_CT_KEY]) if APPROX_CT_KEY in printed else None
    if shave_readout(printed) and printed.get("qft_band") and approx_ct:
        from export_v2 import shave_cut_design
        try:
            original = shave_cut_design.original_work_cuts(printed, printed["qft_band"].get("effective_cuts"))
        except (ValueError, AttributeError) as error:
            raise _comparator_binding_refused(str(error)) from error
        if original is not None:
            approx_ct = original.selection()
    route = printed.get(SCALED_ROUTE_KEY, DEFAULT_SCALED_ROUTE)
    if SCALED_ROUTE_KEY in printed and route not in SCALED_ROUTES[1:]:
        raise _comparator_binding_refused(f"{SCALED_ROUTE_KEY} is {route!r}; ForShor prints one of {list(SCALED_ROUTES[1:])} "
                                          "(route A prints no key)")
    if STEP3_KEY in printed and printed[STEP3_KEY] != "flag_carry":
        raise _comparator_binding_refused(f"{STEP3_KEY} is {printed[STEP3_KEY]!r}; ForShor prints 'flag_carry' only "
                                          "(the hybrid's Step 3 as built prints no key)")
    design = _hybrid_design_of(printed)
    comparator_family = (design or {}).get("comparator")
    # freeing:B2 begin -- a route beside no catalytic comparator family prices the a = -M member alone (hybrid_compose)
    scaled_alone = route != DEFAULT_SCALED_ROUTE and _hybrid_compose().scaled_member_alone(comparator_family)
    # freeing:B2 end
    if route != DEFAULT_SCALED_ROUTE and not (comparator_family and comparator_family["backend"] == "catalytic") \
            and not scaled_alone:
        raise _comparator_binding_refused(f"route {route} builds the a = -M member under a catalytic comparator family, "
                                          "and the design has none")
    # freeing:B3A begin -- an approximate catalytic comparator family beside route A (Lean comparatorFamilyExactOn)
    approx_on_route_a = bool(comparator_family) and _hybrid_compose().approx_family_on_route_a(route, comparator_family)
    # freeing:B3A end
    if comparator_family and comparator_family["target"] != "exact" and not approx_on_route_a:
        raise _comparator_binding_refused("an approximate target on the comparator family would approximate the a = -M "
                                          "member, which is exact only")
    for slot in approx_ct or {}:
        family = APPROX_CT_SLOTS[slot]
        choice = (design or {}).get(family)
        # freeing:B1 begin -- an exact family choice governs the members that are not cut; an approximate one is refused
        if choice and choice != {"backend": "ross_selinger", "target": "exact"} and choice.get("target") != "exact":
        # freeing:B1 end
            raise _comparator_binding_refused(f"the `{family}` family carries a cutoff ({slot}) and a {choice['backend']}/"
                                              f"{choice['target']} QFT choice: two constructions of the same transforms")
    out = {"comparator": COMPARATOR_LABEL, "readout": readout, "approx_ct": approx_ct, "scaled_route": route,
           "design": design, "hybrid": block}
    if STEP3_KEY in printed:
        out["step3"] = printed[STEP3_KEY]
    return out


def bind_comparator(policy, printed: Dict[str, Any], lean_source: str, provider=None) -> Optional[Dict[str, Any]]:
    """Hand a compiled hybrid selection to the hybrid overlay (`export_v2.comparator_overlay`), or None for the
    default comparator. The call is `bind_compiled_hybrid(policy, printed, verifier_pin=VERIFIER_PIN, lean_source=<bytes>,
    selection=compiled_comparator(printed))`, and its `ValueError` is a refusal at stage `forshor`, as the readout's is.
    The verifier route calls it after the readout binding (`_verify_submission`) and the publisher re-binds it
    (`publish_verification`). Raises `Refused`."""
    steps_doc = printed                                   # freeing:A1 (the stripped document carries its catalytic steps)
    printed = aqft_folded(printed)
    selection = compiled_comparator(printed)
    if selection is None:
        return None
    if shave_readout(printed):
        from export_v2.canon import policy_digest, sha256_hex
        from export_v2.readout_overlay import VERIFIER_PIN
        from export_v2.shave_provider import BoundHybrid
        check_overflow_binding(printed, overflow_declared(lean_source))
        check_comparator_binding(printed, comparator_declared(lean_source))
        ir = printed.get("full_board", printed).get("shave_ir")
        if (getattr(provider, "route", None) != "shave" or provider.comparator != "hybrid" or not ir
                or provider.full_ir_digest != sha256_hex(ir) or policy_digest(provider.policy.to_json()) != policy_digest(policy.to_json())):
            raise _comparator_binding_refused("the submitted policy and checked AF hybrid circuit disagree")
        source = lean_source.encode("utf-8")
        evidence = {"selection": {k: v for k, v in selection.items() if k != "hybrid"},
                    "policyDigest": policy_digest(policy.to_json()), "sourceSha256": hashlib.sha256(source).hexdigest(),
                    "irSha256": provider.full_ir_digest, "verdict": "AF"}
        if selection["readout"] == "semiclassical":
            require_semiclassical_declared(lean_source)
            evidence["readout"] = provider.readout_evidence(printed, VERIFIER_PIN, source)
            return BoundHybrid("measured", evidence)
        refuse_unqualified_design(lean_source)
        return BoundHybrid("coherent", evidence)
    try:
        from export_v2 import comparator_overlay
        from export_v2 import hybrid_compose        # freeing:HC
    except ImportError:
        raise Refused("format", f"{COMPARATOR_BINDING_REFUSAL}: this checkout has no comparator overlay") from None
    block = printed.get(HYBRID_BLOCK_KEY)
    if provider is None and isinstance(block, dict) and HYBRID_LOWERER_KEY in block:
        # The record is checked against a tree's provider by the binding; nothing there reads it for a band policy.
        raise Refused("forshor", HYBRID_LOWERER_REFUSAL)
    try:
        # freeing:A1 begin
        from export_v2 import steps_compose
        # freeing:A1 end
        if provider is not None:
            from export_v2 import request
            # freeing:HC begin -- the old binder first, the fork only where it refuses (hybrid_compose.bind_provider_hybrid)
            return steps_compose.attach_steps(hybrid_compose.bind_provider_hybrid(  # freeing:A1
                provider, printed, lean_source=lean_source.encode("utf-8"), selection=selection), steps_doc)
            # freeing:HC end
        # freeing:HC begin
        return steps_compose.attach_steps(hybrid_compose.bind_compiled_hybrid(  # freeing:A1
            policy, printed, verifier_pin=comparator_overlay.VERIFIER_PIN, lean_source=lean_source.encode("utf-8"),
            selection=selection), steps_doc)
        # freeing:HC end
    except ValueError as error:
        raise Refused("forshor", str(error)) from error


#: The leading sentence of the verifier's refusal of a hybrid whose full-board row cannot be priced at the one delta it is
#: published at; the overlay's own refusal (e.g. `R:budget: ...`) follows it.
HYBRID_POOL_REFUSAL = ("this HRS-PP-hybrid selection is not accepted: its full-board row is priced at delta 1e-2 only, "
                       "and its error allowances must fit that delta's rotation pool (0.5 x 1e-2 = 0.005)")


def check_hybrid_pool(policy, bound, printed: Dict[str, Any], provider=None) -> None:
    """Price the bound hybrid's full-board row at `mapping.HYBRID_DELTA`, with the synthesis methods and the full-board
    primitive the publisher will price beside it (`pricing.price_views`, the overlays' own ledgers), so a selection
    whose allowances do not fit that pool is refused at verification, by name, and never fails at publication instead.
    Raises `Refused`."""
    from export_v2 import mapping, pricing
    from export_v2.request import full_primitive_of
    try:
        options = {}
        rotations = fallback_rotations(without_primitive(printed), hybrid=True)[1]
        if getattr(provider, "route", None) == "shave" and FULL_RUN_KEY in printed:
            from export_v2 import shave_cut_design
            design, rotations = shave_cut_design.selection(printed)
            # split_run restores RS for kick overrides. Match the publisher's
            # ordinary split only for a lone, existing AF hybrid step.
            body = (printed[FULL_RUN_KEY] or {}).get('design') or {}
            if (not design and len(rotations) == 1 and set(rotations) <= {'step1', 'step2', 'step5'}
                    and body.get('phase_product') == {next(iter(rotations)): {'backend': 'ross_selinger'}}
                    and set(body) <= {'schema', 'phase_product'}
                    and not getattr(provider, 'hybrid_cuts', None)
                    and not {PRIMITIVE_KEY, LEAF_KEY, AQFT_KEY, 'shave_kick_full_board'} & printed.keys()):
                rotations = {}
            if design:
                options["design"] = design
        selector = full_primitive_of(printed)
        pricing.price_views(policy if provider is None else provider, "verification", mapping.HYBRID_DELTA, ["full"],
                            measured=bound.readout == "measured",
                            hybrid=bound, **options, **({"fallback": rotations} if rotations else {}),
                            **({"full_primitive": selector} if selector is not None else {}))
    except ValueError as error:
        raise Refused("forshor", f"{HYBRID_POOL_REFUSAL}: {error}") from error


#: The leading sentence of a leaf whose price the boards refuse, at verification.
LEAF_PRICE_REFUSAL = "this PhaseProduct leaf is not priced"


def check_leaf_prices(policy, printed: Dict[str, Any], comparator=None, provider=None) -> None:
    """Price a printed rotations or cma leaf at `mapping.DESIGN_DELTA` on the PhaseProduct and the full board, with the
    design, the synthesis methods and the hybrid the publisher will price beside it (`pricing.price_views`, a dry run:
    nothing is published or archived), so a leaf the boards refuse -- a grid edge, a budget, no catalytic shape, no site
    -- is refused at verification by its own class, never at publication. Raises `Refused`."""
    leaf = compiled_leaf(printed)
    if leaf is None or not leaf.printed:
        return
    from export_v2 import full_leaf_overlay, full_run_design, mapping, pricing
    from export_v2.fallback_overlay import split_rotations
    selection = printed.get(FULL_RUN_KEY)
    try:
        if getattr(provider, "route", None) == "shave" and measured_shave_profile(printed):
            pricing.price_views(provider, "verification", mapping.DESIGN_DELTA, ["pp", "full"], measured=True,
                                design={"quotient": selection["profile"]}, leaf=leaf)
            return
        # freeing:G3 begin
        coherent_leaf = comparator is None and selection is not None and printed.get("submitted_readout") == "coherent"
        if coherent_leaf:
            from export_v2 import coherent_leaf_overlay, coherent_synthesis
            split_rotations = coherent_synthesis.split_rotations
        # freeing:G3 end
        # freeing:H5 begin -- the hybrid's leaf scopes keep a Step 4 method (hybrid_compose.leaf_scopes)
        rotations = coherent_leaf_overlay.leaf_scopes(selection) if coherent_leaf else \
            (_hybrid_compose().leaf_scopes if comparator is not None else full_leaf_overlay.leaf_scopes)(
                selection, hybrid=comparator is not None)
        # freeing:H5 end
        design = None
        if comparator is None and selection is not None:
            stripped = split_rotations(selection)[0]
            design = full_run_design.design_of(stripped) if stripped is not None else None
        pricing.price_views(policy if provider is None else provider, "verification", mapping.DESIGN_DELTA, ["pp", "full"],
                            measured=printed.get("submitted_readout") == "semiclassical",
                            **({"design": design} if design is not None else {}),
                            **({"hybrid": comparator} if comparator is not None else {}),
                            **({"fallback": rotations} if rotations else {}), leaf=leaf)
    except ValueError as error:
        raise Refused("format", f"{LEAF_PRICE_REFUSAL}: {error}") from error


def check_legacy_full_run_source(source: str) -> bool:
    """The CI source gate's full-run rule, applied to the submitted source: True when it declares an admitted
    reference-topology design (only ever beside the semiclassical readout declaration), False when it declares none
    or the explicit default `.reference`. Raises `ValueError` with the gate's own message otherwise."""
    sys.path.insert(0, str(HERE.parent))
    from scripts.ci.policy_source import check_full_run_selector, strip_lean_comments
    return check_full_run_selector(strip_lean_comments(source))


#: The refusal for a compiled export whose full-run selection is not the one its own source declares.
FULL_RUN_BINDING_REFUSAL = "the compiled full-run design does not match the submitted Lean file"
#: Why a declared design is refused when the run is not pricing the semiclassical readout.
FULL_RUN_PRICED_WITH_READOUT = ("submittedFullRunDesign is not accepted as written: a full-run design is priced only "
                                "together with the semiclassical readout")


def check_full_run_binding(source: str, document: Any) -> bool:
    """A compiled full-run selection must be the one the submitted source declares: the export carries
    `submitted_full_run` exactly when the source declares an admitted design. The verifier guarantees this for its
    own build; a receipt whose document names a selection its own source does not (or the reverse) is refused here,
    by name, before anything is priced or archived. Returns whether a design is declared. Raises `Refused`."""
    try:
        declared = check_legacy_full_run_source(source)
    except ValueError as error:
        raise Refused("format", str(error)) from error
    present = isinstance(document, dict) and FULL_RUN_KEY in document
    if present and shave_readout(document):
        from scripts.ci.policy_source import declared_shave_quotient
        named = declared_shave_quotient(source)
        selection = document[FULL_RUN_KEY]
        if not isinstance(selection, dict) or selection.get("profile") != named:
            raise Refused("format", f"{FULL_RUN_BINDING_REFUSAL}: the printed profile does not match the submitted design")
    if present != declared:
        raise Refused("format", f"{FULL_RUN_BINDING_REFUSAL}: the export "
                                + ("names a full-run design the file does not declare" if present else
                                   "names no full-run design although the file declares one"))
    return declared


def require_legacy_export(check, document: Dict[str, Any]) -> None:
    try:
        check(document)
    except ValueError as error:
        raise Refused("format", str(error)) from error


def require_coherent_export(document: Dict[str, Any]) -> None:
    require_legacy_export(check_coherent_export, document)


#: The one top-level key a compiled export names its full-run selection in (`policy_options.DESIGN_KEYS`).
FULL_RUN_KEY = "submitted_full_run"


def compiled_full_run(printed: Any, *, measured: bool = False) -> tuple:
    """`(selection, design)` for a compiled export: the engine `design` its full-run selection converts to.

    `(None, None)` means "no selection to convert", and the caller then applies the ordinary export checks. That is the
    answer in two cases, and both are deliberate:

      * the document names no selection at all -- the reference pipeline, priced exactly as it always was;
      * this checkout has no `export_v2.full_run_design` converter.
        Then a document that DOES name a selection falls through to `check_no_full_run_export`, which refuses it with
        the standing message. A selection is never read as the default and never priced as one.

    A selection the converter cannot express is refused BY NAME, with the converter's own wording. On a `measured`
    export the conversion is `readout_qft_overlay.design_of_measured`, which also refuses the `exponent` family the
    readout replaces -- on the raw selection, before an all-exact design collapses to None."""
    if not isinstance(printed, dict) or FULL_RUN_KEY not in printed:
        return None, None
    try:
        from export_v2 import full_run_design
    except ImportError:
        return None, None
    try:
        selection = full_run_design.selection_of(printed)
        if measured:
            from export_v2.readout_qft_overlay import design_of_measured
            # A rotation-fallback selection is split first (`fallback_overlay.split_rotations`, refusing by name
            # what it cannot name); the QFT design left over converts exactly as before. A selection with no rotation
            # backend is returned by the split untouched.
            stripped, _rotations = _fallback_split(selection)
            return selection, design_of_measured(stripped)
        # freeing:G2 begin
        if coherent_full_run(printed):
            from export_v2.coherent_synthesis import split_rotations as _coherent_split
            return selection, full_run_design.design_of(_coherent_split(selection)[0])    # the methods are priced by `fallback`
        # freeing:G2 end
        return selection, full_run_design.design_of(selection)
    except ValueError as error:
        raise Refused("format", str(error)) from error


#: The one full-run design offered beside the coherent readout, and its refusal.
COHERENT_DESIGN_FAMILIES = ("exponent",)
COHERENT_DESIGN_REFUSAL = "compiled submitted_full_run is not accepted beside the coherent readout"


def coherent_design_declared(source: str) -> bool:
    """Whether the submitted source declares the exponent QFT family beside the coherent readout, by the CI source
    gate's own recogniser (`policy_source.declared_coherent_design`). Raises `Refused` with the gate's message for a
    declaration it refuses."""
    sys.path.insert(0, str(HERE.parent))
    from scripts.ci.policy_source import declared_coherent_design
    try:
        return declared_coherent_design(source)
    except ValueError as error:
        raise Refused("format", str(error)) from error


def _fallback_split(selection, *, hybrid: bool = False):
    try:
        from export_v2 import fallback_overlay
    except ImportError:
        return selection, {}
    # freeing:A2 begin
    if hybrid:
        return _hybrid_compose().split_rotations(selection, hybrid=True)
    # freeing:A2 end
    # freeing:H3 begin -- a selective kick is set aside first (`kick_overlay`, priced on its own; `check_kick_beside` rules on the pair)
    from export_v2 import kick_overlay
    selection = kick_overlay.split_kicks(selection)[0]
    # freeing:H3 end
    return fallback_overlay.split_rotations(selection, hybrid=hybrid)


def b2_preparation_result(policy) -> Dict[str, Any]:
    """The catalyst preparation words for the PhaseProduct row (`export_v2.b2_preparation.run_driver`). A
    missing synthesiser is an `Incomplete` (an operator-side stop), a failed certificate a `Refused`."""
    from export_v2 import b2_preparation
    try:
        return b2_preparation.run_driver(policy)
    except ValueError as error:
        if str(error).startswith("R:b2-preparation-unpriced"):
            raise Incomplete("synthesis", str(error)) from error
        raise Refused("forshor", str(error)) from error


def fallback_rotations(printed: Any, *, hybrid: bool = False) -> tuple:
    """`(printed without its rotation backends, {family: "fallback"})` for a compiled export (`printed` itself and
    `{}` when it names none). A refusal of the split (`fallback_overlay.FallbackRefused`) is a `Refused` by name."""
    if not isinstance(printed, dict) or FULL_RUN_KEY not in printed:
        return printed, {}
    try:
        from export_v2 import fallback_overlay
    except ImportError:
        return printed, {}
    try:
        # freeing:G2 begin
        if printed.get("submitted_readout") == "coherent":
            from export_v2 import coherent_synthesis
            return coherent_synthesis.strip_document(printed, hybrid=hybrid)
        # freeing:G2 end
        # freeing:A1 begin -- steps_compose.strip_document sets the catalytic steps aside; on the hybrid the rest goes through
        # hybrid_compose.strip_document (freeing:A2: a Step 4 method beside the hybrid is kept, the hybrid's own P4 sites)
        from export_v2 import steps_compose
        return steps_compose.strip_document(printed, hybrid=hybrid)
        # freeing:A1 end
    except ValueError as error:
        raise Refused("format", str(error)) from error


def coherent_full_run(document: Any) -> bool:
    """Whether a compiled export is a coherent one (`submitted_readout` "coherent", the coherent schema) that names a
    full-run selection."""
    return (isinstance(document, dict) and FULL_RUN_KEY in document and document.get("submitted_readout") == "coherent"
            and (document.get("schema") == "forshor.policy-submission/v1" or shave_readout(document) == "coherent"))


def check_coherent_full_run_export(document: Any, hybrid: Optional[bool] = None) -> None:
    """The gate for a full-run selection on a coherent export. It must be the shape ForShor prints for an
    exponent-only design (`FullRunDesign.coherentBody?`): a `forshor.full-run-selection/v1` object naming a
    `forshor.design-local/v1` body whose `qft` object holds the `exponent` family and nothing else. Anything else is
    refused here by name, before it is converted. Raises `Refused`."""
    selection = document.get(FULL_RUN_KEY) if isinstance(document, dict) else None
    body = selection.get("design") if isinstance(selection, dict) else None
    ok = (isinstance(selection, dict) and set(selection) == {"schema", "design"}
          and selection.get("schema") == "forshor.full-run-selection/v1" and isinstance(body, dict)
          and set(body) == {"schema", "qft"} and body.get("schema") == "forshor.design-local/v1"
          and isinstance(body.get("qft"), dict) and set(body["qft"]) == set(COHERENT_DESIGN_FAMILIES))
    # freeing:G1 begin
    if not ok or (isinstance(body["qft"].get(COHERENT_DESIGN_FAMILIES[0]), dict)
                  and "rotation_backend" in body["qft"][COHERENT_DESIGN_FAMILIES[0]]):
        from export_v2 import coherent_design_overlay
        if (why := coherent_design_overlay.export_problem(document, hybrid=(isinstance(document, dict) and COMPARATOR_KEY in document)
                                                                       if hybrid is None else hybrid)) is None:
            for family, choice in (body.get("qft") or {}).items():
                chosen = {k: v for k, v in choice.items() if k != "rotation_backend"} if isinstance(choice, dict) else choice
                if chosen or not isinstance(choice, dict):          # a family that held only its rotation backend names no choice
                    _qft_choice_of(family, chosen)
            return
        raise Refused("format", f"{COHERENT_DESIGN_REFUSAL}: {why}")
    # freeing:G1 end
    if not ok:
        raise Refused("format", f"{COHERENT_DESIGN_REFUSAL}: beside the coherent readout the one design offered is the "
                                f"`exponent` QFT family alone, as ForShor prints it, and the export carries {selection!r}")
    _qft_choice_of("exponent", body["qft"]["exponent"])


#: Why a coherent hybrid's design is refused when it holds more than synthesis methods, or a method on a site the
#: coherent run does not offer one.
COHERENT_METHODS_REFUSAL = "compiled submitted_full_run is not accepted beside the coherent HRS-PP-hybrid"


def check_coherent_hybrid_methods(document: Any) -> None:
    """The gate for a full-run selection on a coherent HRS-PP-hybrid export that names synthesis methods. Beside the
    coherent readout a methods design holds methods ALONE (`FullRunDesign.methodsOnly`): no QFT choice (the exponent
    family and its methods stay refused, as on the coherent reference run), no catalytic phase-product step, and no
    Step 4 method (the hybrid removes that product). Raises `Refused`."""
    from export_v2 import fallback_overlay
    rest, methods = fallback_rotations(document, hybrid=True)
    # freeing:A2 begin -- a Step 4 method beside the coherent hybrid is a method on the hybrid's own P4 sites (kept)
    # freeing:A2 end
    # freeing:G2 begin
    if FULL_RUN_KEY in rest:
        check_coherent_full_run_export(rest, hybrid=True)       # a design beside the methods: the coherent design export shape
    # freeing:G2 end


def readout_route_gate(document: Any) -> bool:
    """The export gate of the readout route (`--readout submitted`): the hybrid's keys set aside (they are bound by
    `bind_comparator`), then -- the exponent family beside the coherent readout -- a coherent export's exponent design checked by `check_coherent_full_run_export` and
    set aside too, and the measured gate on the rest (which, with no selection left, rules only on the comparator keys).
    A coherent HRS-PP-hybrid whose design names synthesis methods is checked by `check_coherent_hybrid_methods`, which also
    sets it aside. Returns whether the export is a coherent exponent design. Raises `Refused`."""
    hybrid = isinstance(document, dict) and COMPARATOR_KEY in document
    gated = without_comparator(document) if hybrid else document
    if hybrid and coherent_full_run(gated) and fallback_rotations(gated, hybrid=True)[1]:
        check_coherent_hybrid_methods(gated)
        gated = without_full_run(gated)
    # freeing:G1h begin -- a coherent hybrid's wide design body (the exponent family with other families) is the hybrid's own
    if hybrid and coherent_full_run(gated) and _hybrid_compose().coherent_wide_families(
            gated, _qft_choice_of, _comparator_binding_refused) is not None:
        gated = without_full_run(gated)
    # freeing:G1h end
    coherent = coherent_full_run(gated)
    if coherent:
        check_coherent_full_run_export(gated)
        gated = without_full_run(gated)
    require_legacy_export(check_measured_full_run_export, gated)
    return coherent


def without_full_run(document: Any) -> Any:
    """The compiled document without `submitted_full_run`: what the coherent export gates rule on once a coherent
    exponent design has been checked (`check_coherent_full_run_export`) and bound (`check_full_run_binding`)."""
    if not isinstance(document, dict):
        return document
    return {k: v for k, v in document.items() if k != FULL_RUN_KEY}


def require_readout_epoch(model: Dict[str, Any]) -> None:
    """The measured readout rule is qualified for ONE epoch. A checkout whose engine is at another epoch cannot rule on
    a measured submission at all, so this is an operator-side stop and NOT a verdict on the policy: it is `Incomplete`
    at stage `epoch`, which `scripts/ci/notify_submitters.js` (LIMIT_STAGES) already reports to the submitter as
    incomplete/limits. Checked BEFORE `bind_compiled_readout`, whose own epoch `ValueError` would otherwise surface as
    `Refused("forshor", ...)` -- telling a participant their policy is wrong when the engine checkout is the thing that
    does not match. The cause belongs to the operator, so the message says so."""
    from export_v2.canon import epoch_of
    from export_v2.readout_overlay import EPOCH as READOUT_EPOCH
    if epoch_of(model) != READOUT_EPOCH:
        raise Incomplete("epoch", f"this checkout's engine is at epoch {epoch_of(model)} and the measured readout rule is "
                                  f"qualified for {READOUT_EPOCH}; the submission was not examined")


def require_primitive_epoch(model: Dict[str, Any]) -> None:
    """The standalone primitive rule is qualified for ONE epoch, exactly as the measured readout rule is. A checkout
    whose engine is at another epoch cannot rule on a primitive submission at all, so this is an operator-side stop and
    NOT a verdict on the policy: `Incomplete` at stage `epoch`, which `scripts/ci/notify_submitters.js` (LIMIT_STAGES)
    already reports to the submitter as incomplete/limits. Checked BEFORE `bind_compiled_primitive`, whose own epoch
    `ValueError` would otherwise surface as `Refused("forshor", ...)` -- telling a participant their policy is wrong
    when the engine checkout is the thing that does not match. The readout overlay's precedent, applied to the second one."""
    from export_v2.canon import epoch_of
    from export_v2.primitive_overlay import EPOCH as PRIMITIVE_EPOCH
    if epoch_of(model) != PRIMITIVE_EPOCH:
        raise Incomplete("epoch", f"this checkout's engine is at epoch {epoch_of(model)} and the standalone primitive "
                                  f"rule is qualified for {PRIMITIVE_EPOCH}; the submission was not examined "
                                  "(an operator-side stop, not a verdict on the policy)")


def bind_qualified_primitive(policy, printed: Dict[str, Any], lean_source: str) -> Dict[str, Any]:
    """The standalone primitive evidence for a qualified export, derived HERE from the compiled document and the
    submitted source by `primitive_overlay.bind_compiled_primitive` -- the document's own claim is never the proof.
    A selector bound to another policy, another board or another verifier is refused and prices nothing.
    Raises `Refused`."""
    from export_v2.primitive_overlay import VERIFIER_PIN, bind_compiled_primitive
    try:
        return bind_compiled_primitive(policy, printed, verifier_pin=VERIFIER_PIN,
                                       lean_source=lean_source.encode("utf-8"))
    except ValueError as error:
        raise Refused("forshor", str(error)) from error


def bind_measured_readout(verification: Dict[str, Any], policy, printed: Dict[str, Any], *, stored: bool = False,
                          provider=None) -> Dict[str, Any]:
    """The readout evidence for a qualified measured export, re-derived HERE from the compiled document and the
    submitted source. The receipt's own `localReadoutQualification.evidence` is never the proof: it is compared with
    what `bind_compiled_readout` independently produces, so evidence bound to another source, or naming another
    verifier, is refused rather than published. `stored` (a receipt this run did not produce) admits, and only then,
    evidence archived under a recorded earlier verifier pin (`export_v2.readout_pins`); the evidence returned
    is then the stored one. Raises `Refused`."""
    from export_v2 import readout_pins
    from export_v2.readout_overlay import VERIFIER_PIN, bind_compiled_readout
    source = verification.get("leanSource")
    if not isinstance(source, str):
        raise Refused("format", "a qualified measured readout needs the submitted Lean source it was compiled from")
    qualification = verification.get("localReadoutQualification")
    if not isinstance(qualification, dict) or qualification.get("mode") != "semiclassical" \
            or printed.get("submitted_readout") != "semiclassical":
        raise Refused("forshor", "missing or mismatched compiled readout selection")
    try:
        readout = (bind_compiled_readout(policy, printed, verifier_pin=VERIFIER_PIN, lean_source=source.encode("utf-8"))
                   if provider is None else provider.readout_evidence(printed, VERIFIER_PIN, source.encode("utf-8")))
    except ValueError as error:
        raise Refused("forshor", str(error)) from error
    try:
        return readout_pins.admit(qualification.get("evidence"), readout, stored_evidence=stored)
    except ValueError as error:
        raise Refused("forshor", str(error)) from error


#: The leading sentence of the refusal for a failed ForShor build; Lean's error lines follow it.
BUILD_FAILED = "ForShor's build of the policy template failed: "
#: The bound on the refusal when several Lean errors are reported (`lean_build_errors`): below the 1,500 characters a
#: pull-request comment shows of a reason (`scripts/ci/notify_submitters.js` MAX_REASON_CHARS), with room for the
#: leading sentence. `scripts/policy_verifier.py` keeps the same bound for such a refusal.
MULTI_CAUSE_CHARS = 1400


def lean_causes(lines: List[str]) -> List[str]:
    """The Lean error lines that state a cause: every `error:` line except the build's closing `error: build failed`
    and the secondary `... is not kernel-checked` audit line a refused rule's theorem also produces."""
    return [line for line in lines if line.startswith("error:") and line.strip() != "error: build failed"
            and "is not kernel-checked" not in line]


def _gate_seconds(deadline: Optional[Deadline]) -> float:
    """The time ForShor's lexical gate may take: at most `SOURCE_GATE_SECONDS`, and what is left of the deadline."""
    try:
        return (deadline or Deadline()).cap("ForShor's lexical gate", SOURCE_GATE_SECONDS)
    except StageBudgetExhausted as exhausted:
        raise Incomplete("timeout", str(exhausted)) from None


def lean_build_errors(text: str) -> str:
    """What a failed build's refusal reports of the build log `text`.

    The cut is the first six lines naming an error, joined, at most 900 characters, and it stays exactly
    that whenever it shows every cause whole, or there is one cause at most: a single-cause refusal is that cut. When several Lean rules refuse (e.g. three `Shor.OptIn` messages and their audit lines),
    that cut ended inside the third message and would hide a fourth entirely, so then every cause's line is kept, in
    order, each whole if they fit `MULTI_CAUSE_CHARS` (else each cut to an equal share), followed by as many of the
    remaining error lines as still fit."""
    errors = [line for line in text.splitlines() if "error" in line.lower()]          # Lean's own error lines, not the tail of a long build log
    old = ("\n".join(errors[:6]) or text[-500:])[:900]
    causes = lean_causes(errors)
    if len(causes) <= 1 or all(cause in old.split("\n") for cause in causes):
        return old
    budget = MULTI_CAUSE_CHARS - len(BUILD_FAILED)
    if sum(len(c) + 1 for c in causes) - 1 > budget:
        share = budget // len(causes) - 1
        return "\n".join(c if len(c) <= share else c[:share - 1] + "…" for c in causes)
    kept = list(causes)
    for line in errors:
        if line not in causes and sum(len(k) + 1 for k in kept) + len(line) <= budget:
            kept.append(line)
    return "\n".join(kept)


def _guarded_lake(args: List[str], cwd: Path, timeout: float, lock_fd: int, log: Optional[Path], subject: str,
                  timed_out: str, deadline: Optional[Deadline] = None) -> "subprocess.CompletedProcess":
    """`subprocess.run` of a ForShor `lake` command, as the tree route runs its own (`tree_route.guard`): in its own process group, so a
    time limit ends `lean` too, and a command the system's out-of-memory killer ended is `Incomplete("memory")`, not a refusal of the policy.
    There is no memory cap by default; `POLICY_GUARD_CAP_MB` switches one on (a stop on it is `Incomplete("memory")` too). `log` takes stdout
    and stderr together as they are written (the `lake build` form); None captures both as text. A command that ends by itself returns what
    `subprocess.run` returned, unchanged.

    The command runs for at most `timeout` seconds and never past `deadline` (see `memcap.Deadline`): with too little time left it is not
    started, and a stop on what was left says so, naming `subject`; both are `Incomplete("timeout")`."""
    deadline = deadline or Deadline()
    try:
        cap = deadline.cap(subject, timeout)
    except StageBudgetExhausted as exhausted:
        raise Incomplete("timeout", str(exhausted)) from None
    cap_mb = guard.cap_mb_from_env()          # no memory cap unless the operator set POLICY_GUARD_CAP_MB
    ran = guard.run(args, cwd=cwd, timeout=cap, cap_bytes=None if cap_mb is None else cap_mb << 20, pass_fds=(lock_fd,),
                    stdout_path=log, merge_stderr=log is not None)
    if ran["outcome"] == "timeout":
        raise Incomplete("timeout", timed_out if cap >= timeout else f"{subject} reached the end of the job's time budget ({cap:g}s were left when it started)")
    if ran["outcome"] == "memory":
        raise Incomplete("memory", f"{subject} reached the memory limit ({ran['reason']})")
    texts = (ran["stdout"], ran["stderr"])
    if log is not None and ran["returncode"] not in (None, 0):
        texts += (log.read_text(errors="replace"),)          # `lake build` logs its killed `lean` child here and exits 1
    killed = guard.sigkill_code(ran["returncode"], *texts)
    if killed is not None:
        raise Incomplete("memory", f"{subject} was killed with SIGKILL (code {killed}): the runner's out-of-memory killer")
    return subprocess.CompletedProcess(args, ran["returncode"], ran["stdout"], ran["stderr"])


def _not_a_verdict(returncode: Optional[int], text: str, subject: str, executable: bool = False) -> None:
    """Raise `Incomplete` when a ForShor command that failed ended in a way that is not a verdict on the policy; return when it is one.
    Decided from the command's own exit status and from the error messages Lean itself reported for a source file (`memcap.lean_stop`):
    Lean's memory limit is a memory stop, its recursion, heartbeat and stack limits are deterministic stops (the same policy stops the same way), and a failed build with no Lean error message at all (a crash, a full disk, a missing
    toolchain) is a tool failure. A refusal of the printed checks (`executable`: `lake exe`, a program that exits 1 with its message) is a
    verdict unless the program died of a signal (a negative status, or 128 and above)."""
    if executable:
        if returncode is not None and (returncode < 0 or returncode >= 128):
            raise Incomplete("tool", f"{subject} ended with exit status {returncode}, which is a crash and no refusal")
        return
    stop = memcap.lean_stop(subprocess.CompletedProcess([], returncode, text, ""), subject)
    if stop is not None:
        if stop.kind == "deterministic":
            raise Incomplete("unverified", stop.reason, deterministic=True)
        raise Incomplete(stop.kind if stop.kind in INCOMPLETE_STAGES else "tool", stop.reason)


def forshor_build(forshor_tree: Path, template: str, workdir: Path, timeout: int = 7200, kind: str = "pp", *,
                  qualify_readout: bool = False, qualify_primitive: bool = False,
                  deadline: Optional[Deadline] = None) -> Dict[str, Any]:
    """The Lean file as ForShor's template (`kind`: `pp` or `ptp`), in a disposable copy of the checkout: ForShor's lexical gate, its build, then the document its
    executable prints. Raises `Refused` at stage `lexical` or `forshor`; the file is only ever compiled, never run by us. Every Lean command runs for at most
    `timeout` seconds and never past `deadline` (default: none)."""
    workdir = workdir.resolve()
    workdir.mkdir(parents=True, exist_ok=True)
    with exclusive_attempt(workdir / ".forshor-build.lock") as lock_fd:
        return _forshor_build(forshor_tree, template, workdir, timeout, kind, qualify_readout, qualify_primitive, lock_fd, deadline or Deadline())


def checkout_state(forshor_tree) -> tuple:
    """`(HEAD commit, dirty)` of a ForShor checkout, from git. Raises `Incomplete("tool")` when git cannot say."""
    try:
        actual = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=forshor_tree, text=True, timeout=60).strip()
        dirty = subprocess.check_output(["git", "status", "--porcelain"], cwd=forshor_tree, text=True, timeout=300)
    except (OSError, subprocess.SubprocessError) as error:
        raise Incomplete("tool", f"the ForShor checkout's state could not be read ({type(error).__name__}: {error})") from None
    return actual, bool(dirty)


def _pinned_verifier_or_refused(forshor_tree, template, pin: str, what: str, deadline: Optional[Deadline] = None) -> None:
    """A qualification route compiles in the checkout its rule is PINNED to, and nowhere else: the checkout's HEAD must
    equal `pin` and the tree must be clean, and the source must pass the trusted CI source gate before it is built.
    Shared by the readout and primitive routes so the two cannot drift apart. A checkout that is not the pinned one is a fault of the
    platform, not of the policy: a deterministic stop, never a refusal."""
    actual, dirty = checkout_state(forshor_tree)
    if actual != pin or dirty:
        raise Incomplete("setup", f"{what} requires a clean checkout of the pinned verifier (ForShor {pin[:7]}), and this checkout is "
                                  f"{actual[:7]}{' with local changes' if dirty else ''}", deterministic=True)
    source_gate = HERE.parent / "scripts" / "ci" / "policy_source.py"
    try:
        cap = (deadline or Deadline()).cap("the source gate", SOURCE_GATE_SECONDS)
        checked = subprocess.run([sys.executable, str(source_gate), "--stdin"], input=template, text=True, capture_output=True, timeout=cap)
    except StageBudgetExhausted as exhausted:
        raise Incomplete("timeout", str(exhausted)) from None
    except subprocess.TimeoutExpired:
        raise Incomplete("timeout", "the source gate reached its time limit") from None
    if checked.returncode:
        raise Refused("policy-source", checked.stderr.strip())


#: The most seconds the source scans (the CI source gate, ForShor's lexical gate) may take on one file.
SOURCE_GATE_SECONDS = 300.0
#: Attribute openers (`@[`, `attribute [`) in a policy source. The same bound as the CI source gate (`policy_source.MAX_ATTRIBUTE_OPENERS`), applied here too
#: so that it holds for every caller, not only the CI wrapper: ForShor's lexical shell gate takes time quadratic in their number.
ATTRIBUTE_OPENER = re.compile(r"@\[|attribute\s*\[")


def refuse_attribute_flood(source: str) -> None:
    """Refuse a policy source with more attribute openers than the source gate allows, before any shell scan runs over it."""
    sys.path.append(str(HERE.parent / "scripts" / "ci"))
    import policy_source
    openers = len(ATTRIBUTE_OPENER.findall(source))
    if openers > policy_source.MAX_ATTRIBUTE_OPENERS:
        raise Refused("policy-source", f"Policy.lean has {openers} attribute openers (`@[` or `attribute [`), more than the limit of "
                                       f"{policy_source.MAX_ATTRIBUTE_OPENERS}; the shipped policies use none")


def _forshor_build(forshor_tree, template, workdir, timeout, kind, qualify_readout, qualify_primitive, lock_fd, deadline):
    filename, targets, exe = FORSHOR_KINDS[kind]
    refuse_attribute_flood(template)
    if qualify_readout and qualify_primitive:
        raise Refused("format", "a combined readout and primitive qualification is not admitted (asked for at the ForShor build)")
    if qualify_readout:
        from export_v2.readout_overlay import VERIFIER_PIN
        # freeing:F2 begin
        if kind not in ("pp", "ptp"):
        # freeing:F2 end
            raise Refused("format", "readout qualification only supports PhaseProduct (asked for at the ForShor build)")
        _pinned_verifier_or_refused(forshor_tree, template, VERIFIER_PIN, "readout qualification", deadline)
        # freeing:F2 begin
        if kind == "pp":              # the PhaseTripleProduct executable has no readout argument: it prints the leaf or primitive it is given
        # freeing:F2 end
            exe = [*exe, "--readout", "submitted"]
    if qualify_primitive:
        # The standalone primitive is qualified on BOTH single-product boards (`primitive_overlay.BOARD_SCHEMA`), so
        # unlike readout there is no `kind` restriction here. The pin is the primitive rule's own VERIFIER_PIN, the
        # build the recorded qualification receipts were taken at; it equals the operational pin in
        # `evaluation/policy-trees.json`, so the route compiles in the checkout the policy verifier is provisioned with.
        from export_v2.primitive_overlay import VERIFIER_PIN
        _pinned_verifier_or_refused(forshor_tree, template, VERIFIER_PIN, "primitive qualification", deadline)
        exe = [*exe, "--primitive", "submitted"]
    tree = workdir / "forshor-tree"
    if tree.exists():
        shutil.rmtree(tree)
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
    from tree_copy import copy_lean_tree, core_exe_for, misrouted
    original = (targets, exe)
    if kind == "pp":
        # The PhaseProduct executable carries the HRS hybrid in its import closure; its `_core` twin prints the same document for
        # every source that cannot select the hybrid comparator and is about half the build. The twin is used only when the checkout
        # declares it and the source never names the hybrid; otherwise the full executable is used.
        base = exe[0]
        chosen = core_exe_for(forshor_tree, template, base)
        if chosen != base:
            targets, exe = [chosen if t == base else t for t in targets], [chosen, *exe[1:]]
    copy_lean_tree(forshor_tree, tree)
    if (qualify_readout or qualify_primitive) and (tree / ".git").is_file():
        (tree / ".git").unlink()
    target = tree / "ForShor" / "ShorVerification" / "Submission" / filename
    if not target.parent.is_dir() or (kind == "ptp" and not (target.parent / "PTPPolicyCheck.lean").exists()):
        raise RuntimeError(f"the ForShor checkout has no {'PhaseTripleProduct' if kind == 'ptp' else 'policy'} submission files (it needs ForShor's PTPPolicyCheck and PTPPolicyMain)")
    source = template.encode("utf-8")
    target.unlink(missing_ok=True)  # don't follow an old template symlink in the copy
    target.write_bytes(source)
    gate = guard.run(["bash", "scripts/check_template_lexical.sh", str(target)], cwd=tree, timeout=_gate_seconds(deadline), pass_fds=(lock_fd,))
    if gate["outcome"] == "timeout":
        raise Incomplete("timeout", "ForShor's lexical gate reached its time limit")
    if gate["returncode"] != 0:
        _not_a_verdict(gate["returncode"], "", "ForShor's lexical gate", executable=True)
        raise Refused("lexical", "ForShor's lexical gate refused the file: " + (gate["stdout"] + gate["stderr"])[-500:].strip())
    log = workdir / "forshor.log"
    built = _guarded_lake(["lake", "build", *targets], tree, timeout, lock_fd, log, "ForShor's Lean build",
                          f"ForShor's Lean build reached its {timeout:g}s time limit", deadline)
    if built.returncode != 0:
        text = log.read_text(errors="replace")
        _not_a_verdict(built.returncode, text, "ForShor's Lean build")
        if kind == "pp" and "board_check" in lean_build_errors(text):
            raise Refused("check", BOARD_CHECK_FAILED + lean_build_errors(text))
        raise Refused("forshor", BUILD_FAILED + lean_build_errors(text))
    printed = _guarded_lake(["lake", "exe", *exe], tree, timeout, lock_fd, None, "ForShor's circuit extraction and checks",
                            f"ForShor's circuit extraction and checks reached their {timeout:g}s time limit", deadline)
    if (targets, exe) != original and misrouted(printed.returncode, printed.stderr):
        # The `_core` executable refused a hybrid submission the routing did not recognise: build and run the original.
        targets, exe = original
        built = _guarded_lake(["lake", "build", *targets], tree, timeout, lock_fd, log, "ForShor's Lean build",
                              f"ForShor's Lean build reached its {timeout:g}s time limit", deadline)
        if built.returncode != 0:
            text = log.read_text(errors="replace")
            _not_a_verdict(built.returncode, text, "ForShor's Lean build")
            raise Refused("forshor", BUILD_FAILED + lean_build_errors(text))
        printed = _guarded_lake(["lake", "exe", *exe], tree, timeout, lock_fd, None, "ForShor's circuit extraction and checks",
                                f"ForShor's circuit extraction and checks reached their {timeout:g}s time limit", deadline)
    if printed.returncode != 0:
        _not_a_verdict(printed.returncode, "", "ForShor's circuit extraction and checks", executable=True)
        # shave: the `.shave` executables refuse a cut ledger over the pool (rc 3, `R:shave-hybrid`) with the very message
        # the pricing raises (`shave_provider.CUT_LEDGER_REFUSAL`); it is reported as that refusal. So are the J5 driver's
        # printer refusals (COMPAT #18: its ledger, and a declaration it is not printed beside; `shave_aqft_driver.PRINTER_IDS`)
        from export_v2.shave_aqft_driver import PRINTER_IDS
        ledger = next((ln for ln in (printed.stderr or "").splitlines()
                       if any(i in ln for i in ("(R:shave-hybrid, ", *PRINTER_IDS))), None)
        if printed.returncode == 3 and ledger is not None:
            raise Refused("forshor", ledger.strip())
        raise Refused("forshor", "ForShor's check refused the policy: " + (printed.stderr or printed.stdout)[-500:])
    if target.read_bytes() != source:
        raise RuntimeError("Policy.lean changed during the ForShor compile attempt")
    document = json.loads(printed.stdout)
    if qualify_readout:
        # The measured route is the one route a full-run design publishes on: the verifier emits one only here. The
        # hybrid's keys are bound by `bind_comparator`, so the ordinary gate rules on the rest of the document.
        # freeing:F2 begin
        if kind == "pp":
        # freeing:F2 end
            readout_route_gate(phase_leaf.without_leaf(without_primitive(document)))
    elif qualify_primitive:
        require_legacy_export(check_no_full_run_export, document)
    return document


def forshor_check(eng, P, forshor_tree: Path, workdir: Path, pin: str, timeout: int = 7200, deadline: Optional[Deadline] = None) -> Dict[str, Any]:
    """ForShor's build of the policy's template in a disposable copy of the checkout, then its printed document, then `forshor_record`."""
    import policy_to_template as ptt
    return forshor_record(eng, P, forshor_build(forshor_tree, ptt.template_text(P, "ForShor"), workdir, timeout, deadline=deadline), pin)


def gate_readout_export(lean_text: str, doc: Dict[str, Any], hybrid: bool) -> None:
    """The export gates of the readout route (`--readout submitted`), on a compiled document and the source that
    declares it: the readout route's own gate, the full-run selection bound to the source and converted, the driver and,
    on the hybrid, the comparator selection, all by name before anything is bound or priced. The verifier route runs them
    on ForShor's printed document (`policy_from_lean`) and a tree's verification on the tree's export view
    (`PhaseProduct.export_view`): one set of gates for both. Raises `Refused`."""
    if hybrid:
        # The hybrid: its selection (CT, route, and the design, whose families the comparator overlay prices) is
        # checked by name now, before the mirror runs; the census is bound after it (`bind_comparator`).
        readout_route_gate(without_aqft(without_primitive(doc)))
        check_full_run_binding(lean_text, doc)
        compiled_aqft_composed(doc)  # freeing:C2
        compiled_comparator(fallback_rotations(aqft_folded(doc), hybrid=True)[0])
    else:
        # A full-run design is admitted on the measured route, bound to this source, and converted now so that a
        # selection that is not priced is refused by name before the mirror runs. For the exponent family beside the coherent readout: so is the exponent design on a
        # coherent export, converted by the coherent converter (`full_run_design.design_of`). For catalyticB2 on the full board: the full-board
        # primitive's key is set aside (bound by `bind_full_board_primitive`).
        coherent_design = readout_route_gate(without_aqft(without_primitive(doc)))
        check_full_run_binding(lean_text, doc)
        compiled_full_run(without_primitive(doc), measured=not coherent_design)
        compiled_aqft_composed(doc)  # freeing:C2


def gate_readout_selections(lean_text: str, doc: Dict[str, Any]) -> None:
    """Everything the readout route holds a compiled document to against the source that declares it: each selection
    the document names is the one the file declares (the comparator, the driver, the full-board primitive, the full-run
    design) and passes its export gate (`gate_readout_export`). `policy_from_lean` runs it on ForShor's printed
    policy; a tree's verification runs it on the tree's export view (`PhaseProduct.export_view`). Raises `Refused`."""
    hybrid = comparator_declared(lean_text)
    check_comparator_binding(doc, hybrid)
    check_aqft_binding(doc, aqft_declared(lean_text))
    check_kick_beside(doc)      # freeing:H3
    # The PhaseProduct leaf: bound to the source and to what it is priced beside, then set aside for every other gate.
    leaf = check_leaf_binding(doc, leaf_declared(lean_text))
    if leaf is not None:
        check_leaf_beside(doc)
        check_driver_composed(doc)          # freeing:integration (the leaf is still on the document here; `compiled_aqft_composed` below sees it set aside)
        doc = phase_leaf.without_leaf(doc)
    full_primitive = full_board_primitive_declared(lean_text)
    if full_primitive:
        check_full_board_primitive_binding(doc, full_primitive)
        check_full_board_primitive_beside_composed(doc)  # freeing:C3
    elif PRIMITIVE_KEY in doc:
        raise Refused("format", PRIMITIVE_EXPORT_REFUSAL)
    gate_readout_export(lean_text, doc, hybrid)


def policy_from_lean(eng, lean_text: str, forshor_tree: Optional[Path], workdir: Path, timeout: int = 7200, *,
                     qualify_readout: bool = False, qualify_primitive: bool = False, deadline: Optional[Deadline] = None):
    """A submitted `Policy.lean` (ForShor's PolicyTemplate format for PhaseProduct, its PTPPolicyTemplate format for PhaseTripleProduct, told apart by the namespace it
    declares) to (the policy as site policy JSON, ForShor's printed document). ForShor builds the file, so the document is the policy it kernel-checked; the boards then
    check the same tables in the STO mirror and price them. Only exact widths and the default negation are priced, so a file that asks for anything else is refused
    rather than priced as something it is not.

    `qualify_primitive` is the separate standalone-primitive route, which does NOT publish. On it,
    and only on it, `submittedPrimitive` is not refused and a compiled `submitted_primitive` export is admitted, to be
    bound and priced by `export_v2.primitive_overlay`. Every other route keeps both refusals byte-identical, and the
    explicit default is identical to omission on all of them."""
    if len(lean_text.encode()) > MAX_LEAN_BYTES:
        raise Refused("format", f"the Lean file is larger than {MAX_LEAN_BYTES} bytes")
    if qualify_readout and qualify_primitive:
        # Each overlay re-prices the standalone circuit from the same frozen census and returns a FINAL price, and
        # `primitive_overlay.bind_compiled_primitive` refuses a measured document from the other end. The pair has
        # never had a defined price anywhere in this pipeline, so it is refused rather than priced on a guessed
        # precedence -- the same call as for readout + design.
        raise Refused("format", "a combined measured readout and primitive qualification is not admitted")
    try:
        declares_design = check_legacy_full_run_source(lean_text)
    except ValueError as error:
        raise Refused("format", str(error)) from error
    if declares_design and not qualify_readout:
        # The source gate admits a design only beside the semiclassical readout declaration, and that declaration is
        # refused by `refuse_unqualified_design` below on every route but the measured one. Said here, by name, so the
        # design is not reported as a readout problem.
        raise Refused("format", f"{FULL_RUN_PRICED_WITH_READOUT}, and this check was run without the readout")
    kind = lean_kind(lean_text)
    # The bit-sliced adder is read from the source alone (Lean ignores it), refused by name on any board but PhaseProduct, on
    # the standalone primitive route and beside every option it is not priced with (the source gate's `R:sliced-*`). A source
    # that does not mention it takes none of these lines' branches, so every other submission is checked exactly as before.
    sliced = sliced_declared(lean_text)
    overflow = overflow_declared(lean_text)          # shave: R:shave-pending until the pin ships the AF lowerer
    # freeing:D4 begin
    # (a PhaseTripleProduct policy takes the option: priced on its own board, alone)
    # freeing:D4 end
    if sliced and qualify_primitive:
        raise Refused("format", "R:sliced-primitive: a sliced adder is not priced beside a synthesis primitive, and the primitive "
                                "qualification is local only")
    hybrid = comparator_declared(lean_text)
    if hybrid and not qualify_readout:
        raise Refused("format", f"{COMPARATOR_SOURCE_REFUSAL}: {COMPARATOR_NEEDS_SUBMITTED_READOUT}")
    # On the readout route (the full board's), `.catalyticB2` in its shipped form is admitted and priced on the
    # full board, and `.adaptiveB3` is admitted and ranked where the ancilla-free lowering builds it; everything
    # else keeps the standing refusal.
    full_primitive = qualify_readout and not qualify_primitive and full_board_primitive_declared(lean_text)
    # freeing:F3 begin
    if full_primitive and kind == "ptp":
        from export_v2 import ptp_route
        # freeing:audit-fix S2 -- a PhaseTripleProduct `.catalyticB2` beside the sliced adder is refused by name (it was the sentence of the
        # standalone primitive route, with no id): the board prices the line alone
        if sliced:
            raise Refused("format", "R:sliced-ptp: a PhaseTripleProduct file takes the `slicedAdd` line alone; it is not priced beside `.catalyticB2`")
        full_primitive = ptp_route.admits(lean_text)     # a PhaseTripleProduct `.catalyticB2` beside anything the route does not price keeps its old refusal
    # freeing:F3 end
    # A declared leaf (any form but the default) is compiled by the readout route's build only; on a PhaseTripleProduct file
    # only a `rotations` leaf is an option (the source gate says so too, by name).
    leaf = leaf_declared(lean_text)
    if leaf is not None and (not qualify_readout or qualify_primitive):
        raise Refused("format", f"{LEAF_SOURCE_REFUSAL}: {LEAF_NEEDS_SUBMITTED_READOUT}")
    aqft = aqft_declared(lean_text)
    if aqft and not qualify_readout:
        raise Refused("format", f"submittedAqftDriver is not accepted as written: {AQFT_NEEDS_SUBMITTED_READOUT}")
    if not qualify_primitive and not full_primitive:
        refuse_unqualified_primitive(lean_text)
    # freeing:F2 begin
    from export_v2 import ptp_route
    ptp_option = qualify_readout and not qualify_primitive and kind == "ptp" and ptp_route.admits(lean_text)
    # freeing:F2 end
    if qualify_readout and kind != "pp" and not ptp_option:
        raise Refused("format", "readout qualification only supports PhaseProduct (asked for at intake)")
    if not qualify_readout:
        refuse_unqualified_design(lean_text)
    if forshor_tree is None:
        raise RuntimeError("a Lean policy needs ForShor's build, and no ForShor checkout was given (--forshor-tree)")
    doc = forshor_build(forshor_tree, lean_text, workdir, timeout, kind=kind,
                        **({"qualify_readout": True} if qualify_readout else {}),
                        **({"qualify_primitive": True} if qualify_primitive else {}),
                        **({"deadline": deadline} if deadline is not None else {}))
    if sliced:
        check_sliced_beside(doc)
    check_overflow_binding(doc, overflow)            # shave
    if overflow is not None:
        # shave: the printed AF document is checked against the price, and is all a `.shave` build prints (no grow export)
        provider = shave_document(eng, doc, kind, lean_text)
        return provider.policy.to_json(), doc
    if qualify_readout:
        # freeing:F2 begin
        (ptp_route.gate_selections if ptp_option else gate_readout_selections)(lean_text, doc)
        # freeing:F2 end
    else:
        check_comparator_binding(doc, hybrid)
        check_aqft_binding(doc, aqft)
        if isinstance(doc, dict) and LEAF_KEY in doc:
            raise Refused("format", LEAF_EXPORT_REFUSAL)
        if PRIMITIVE_KEY in doc and not qualify_primitive:
            raise Refused("format", PRIMITIVE_EXPORT_REFUSAL)
        # The route picks the checker, as it already does for readout. A primitive export carries the selector the
        # coherent checker has no opinion on, but it must still name no full-run selection and -- when it names NO
        # primitive at all, which is what the explicit default compiles to -- it is the plain coherent export and gets the
        # coherent checker, so the default path is identical to omission here too.
        if qualify_primitive and PRIMITIVE_KEY in doc:
            require_legacy_export(check_no_full_run_export, doc)
        else:
            require_legacy_export(check_coherent_export, doc)
    bands = doc["bands"]
    check_band_limit(bands)
    if not bands:
        raise Refused("format", "a policy needs at least one band; the bare leaf is not a submission")
    for band in bands:
        if not 2 <= band["k"] <= MAX_FORSHOR_K:
            raise Refused("format", f"band at threshold {band['threshold']} has k = {band['k']}; submissions take 2 <= k <= {MAX_FORSHOR_K}")
    # freeing:I1 begin
    # The scratch negation is priced on the plain coherent band route (`export_v2.negation_overlay`: the PhaseProduct and PhaseTripleProduct
    # boards, beside no other option); on every other route the refusal below stands, with its text unchanged.
    from export_v2 import negation_overlay
    try:
        scratch_priced = negation_overlay.plain_route(doc, qualify_readout=qualify_readout, qualify_primitive=qualify_primitive,
                                                      hybrid=bool(hybrid), full_primitive=bool(full_primitive), aqft=bool(aqft),
                                                      leaf=leaf is not None, sliced=bool(sliced), designed=declares_design)
    except ValueError:                  # a method this module does not name: the refusal below states it
        scratch_priced = False
    # freeing:I1 end
    if doc.get("negation") == "scratch" and not scratch_priced and overflow is None:       # shave: canonicalised
        # freeing:audit-fix S1 -- the scratch negation beside another option is refused by the id `negation_overlay.check_request` names for
        # it (the same flags and order as the publisher's check), so the participant is told which option it does not compose with (RULE-032)
        try:
            from export_v2.readout_overlay import MEASURED_SCHEMA
            measured_doc = isinstance(doc, dict) and doc.get("schema") == MEASURED_SCHEMA
            try:
                from export_v2.fallback_overlay import duplicate_key as _no_key
                if isinstance(doc, dict) and doc.get("submitted_readout") == "coherent":
                    from export_v2.coherent_synthesis import duplicate_key as _no_key
                synthesis_doc = _no_key(fallback_rotations(doc, hybrid=bool(hybrid) or COMPARATOR_KEY in doc)[1],
                                        hybrid=bool(hybrid) or COMPARATOR_KEY in doc) is not None
            except (Refused, ImportError):
                synthesis_doc = False
            negation_overlay.check_request(
                {"method": "scratch", "sourceSha256": "0" * 64}, readout=bool(measured_doc), hybrid=True if hybrid else None,
                aqft=True if aqft else None, primitive=bool(qualify_primitive), full_primitive=True if full_primitive else None,
                fallback=True if synthesis_doc else None,
                design=True if (not measured_doc and not hybrid and coherent_full_run(doc)) else None,
                leaf=leaf, sliced=True if sliced else None)
        except ValueError as error:
            raise Refused("format", str(error)) from error
    if doc.get("negation", "oneQubit") != "oneQubit" and not scratch_priced and overflow is None:      # freeing:I1, shave
        raise Refused("format", f"the policy asks for negation {doc.get('negation')!r}; the boards price oneQubit only (from the compiled Lean export, not the submitted table JSON)")
    if kind == "pp":
        from site_engine import fullalg as fa
        if fa.doc_width_rule(doc) != "exact":
            raise Refused("format", "the policy does not use exact widths; the boards price at exact widths")
        P = policy_from_document(eng, doc)
    else:
        P = policy_from_ptp_document(eng, doc)
    return P.to_json(), doc


def _published_archive_commit(url: str, token: str) -> str:
    """The archive commit the live snapshot records, read from the published dashboard (`/results/v2/dashboard.json`, which a local publisher serves and
    staging serves from the bucket mount). `/v2/state` does not carry it. Without it, pass `archive_commit` (or `--archive`)."""
    try:
        return request_json(url.rstrip("/") + "/results/v2/dashboard.json", token)["publication"]["archiveCommit"]
    except (RetryPublication, RuntimeError, KeyError) as e:
        raise RuntimeError("the archive commit is not in /v2/state: pass --archive-commit (or --archive); "
                           f"reading it from the published dashboard failed ({type(e).__name__})") from None


def _now() -> str:
    return dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


VERIFICATION_SCHEMA = "forshor.policy-verification/v1"
PUBLICATION_SCHEMA = "forshor.publication/v2"


def check_summary(summary: Optional[str], lean_policy: Optional[str]) -> None:
    """The optional `summary.tex` text: the shared rules (`summary_tex.problem`), and it goes with a Lean policy only. Raises `Refused("summary", ...)`. The text is never
    compiled, included or run by anything here: it is carried as data and archived verbatim."""
    if summary is None:
        return
    if lean_policy is None:
        raise Refused("summary", "a summary goes with a submitted Policy.lean, never alone")
    why = summary_tex.problem(summary.encode("utf-8", "surrogatepass"))
    if why:
        raise Refused("summary", why)


def verify_submission(policy_doc: Any, *, lean_policy: Optional[str] = None, summary: Optional[str] = None, login: str, url: Optional[str] = None, token: str = "local", tree: Path, workdir: Path,
                      forshor_tree: Optional[Path] = None, stage_timeout: Optional[int] = None, mirror_timeout: int = 7200,
                      run_mirror_fn: Optional[Callable[..., Dict[str, Any]]] = None, python: str = sys.executable,
                      qualify_readout: bool = False, qualify_primitive: bool = False, publishing: bool = False,
                      log: Callable[[str], None] = lambda s: print(s, flush=True), deadline: Optional[Deadline] = None,
                      pp_entry_dir: Optional[Path] = None) -> Dict[str, Any]:
    """Everything up to the publish: the reserved handle and (when a publisher URL is given) the epoch, then ForShor's gate and build (a Lean submission), the STO mirror
    and ForShor's check. Returns the verification: the policy, ForShor's printed document, the mirror's envelope and the model it was verified under, as data a trusted
    job can publish from (`publish_verification`). Nothing is priced and nothing leaves the machine. Raises `Refused`, `ReservedHandle`, `ModelMismatch`.

    Every wall-clock limit on Lean work (each ForShor build and run, the mirror and its stages, the slot wait) is cut from one deadline: the job's start plus its
    limit minus the reporting reserve (`memcap.Deadline.from_env`; `stage_timeout`, the Lean budget the job computed, stands in for it where there is no job clock).
    A stage that would start with too little left stops as `Incomplete("timeout")` naming itself.

    `pp_entry_dir`: the PhaseProduct-board entry an order-finding submission names (`export_v2.pp_input`, fetched by
    `scripts/ci/pp_entry.py`). The entry must hold this very policy, and its mirror evidence is used instead of running
    the mirror again; without it (a local check) the mirror runs as it always has."""
    workdir.mkdir(parents=True, exist_ok=True)
    deadline = deadline or Deadline.from_env(stage_timeout=stage_timeout)
    with exclusive_attempt(workdir / ".verification.lock"):
        return _verify_submission(policy_doc, lean_policy, summary, login, url, token, tree, workdir, forshor_tree,
                                  stage_timeout, mirror_timeout, run_mirror_fn, python, qualify_readout,
                                  qualify_primitive, publishing, log, deadline, pp_entry_dir)


def _run_mirror_or_incomplete(run, policy_json, board, tree, out_dir, deadline: Optional[Deadline] = None, **kw):
    """`run_mirror`, cut from the deadline, with its outer wall-clock stop reported as `Incomplete` rather than as a bare exception.

    `run_mirror` re-raises `subprocess.TimeoutExpired`, which would otherwise escape `verify_submission` and be caught by the
    CLI's `subprocess.SubprocessError` arm: exit 2 with no stage and without the not-a-verdict sentence. A resource stop is
    INCOMPLETE, never a refusal and never a pass, so the outer limit must agree with the harness's own stage timeout, which
    maps to `Incomplete` through `INCOMPLETE_STAGES`. The mirror is not started with less than a stage's minimum left, and
    neither its outer limit nor the harness's per-stage limit outlives the deadline (the harness is also handed the deadline)."""
    deadline = deadline or Deadline()
    wanted = kw["timeout"]
    try:
        cap = deadline.cap("the Lean mirror", wanted)
    except StageBudgetExhausted as exhausted:
        raise Incomplete("timeout", str(exhausted)) from None
    kw["timeout"] = cap
    if math.isfinite(deadline.remaining()):
        kw["stage_timeout"] = int(min(kw.get("stage_timeout") or cap, cap))
        kw["deadline_epoch"] = deadline.epoch()
    try:
        return run(policy_json, board, tree, out_dir, **kw)
    except subprocess.TimeoutExpired:
        bound = "all that was left of the job's time budget" if cap < wanted else "its own limit"
        raise Incomplete("timeout", f"the Lean mirror reached its {cap:.0f}s wall-clock limit ({bound})") from None


def refuse_awaiting_proofs(provider, printed: Any) -> None:
    """A selector whose Lean proofs the provider's lowerer does not carry yet is refused by name, at verification
    (`pp_provider.TREE_SELECTORS_AWAITING_PROOFS` is the one place that lists them). Raises `Refused`."""
    if provider is None or not isinstance(printed, dict):
        return
    named = {"hrs-pp-hybrid": COMPARATOR_KEY in printed, "aqft-driver": AQFT_KEY in printed}
    for selector in provider.awaiting_proofs:
        if named.get(selector):
            raise Refused("forshor", f"R:tree-lowerer-proofs: a tree's {selector} is not accepted yet: {AWAITING_PROOFS_WHY}")


AWAITING_PROOFS_WHY = ("its error and peak theorems are not proved over this submission's phase-product lowerer yet, "
                       "so a panel would cite a proof of another circuit")


def shave_readout(printed: Any) -> Optional[str]:
    """The selected readout on an AF full-board print. The PTP route has no readout."""
    from export_v2 import shave_ir
    if not isinstance(printed, dict) or printed.get("schema") not in (shave_ir.DOCUMENT_SCHEMA_V2, shave_ir.TREE_DOCUMENT_SCHEMA):
        return None
    if printed.get("policy_schema") == shave_ir.PTP_DOCUMENT_SCHEMA:
        if "submitted_readout" in printed:
            raise Refused("forshor", "a PhaseTripleProduct print cannot select an order-finding readout")
        return None
    check_overflow_binding(printed, "shave")
    selected = printed.get("submitted_readout")
    if selected not in ("coherent", "semiclassical"):
        raise Refused("forshor", "missing or mismatched compiled readout selection")
    return selected


def measured_shave_profile(printed):
    """An AF profile is not a grow QFT overlay: validate its complete selection before conversion."""
    if shave_readout(printed) != "semiclassical" or FULL_RUN_KEY not in printed:
        return None
    from export_v2 import full_run_design, shave_quotient
    selection = printed[FULL_RUN_KEY]
    if not isinstance(selection, dict) or "profile" not in selection:
        return None
    if (set(selection) != {"profile", "schema"} or selection["schema"] != full_run_design.SELECTION_SCHEMA
            or selection["profile"] not in shave_quotient.PRICED or COMPARATOR_KEY in printed or AQFT_KEY in printed):
        raise Refused("format", f"{FULL_RUN_BINDING_REFUSAL}: invalid ancilla-free quotient profile")
    return selection


def bind_readout_route(P, printed: Dict[str, Any], lean_source: str, model: Dict[str, Any], *, provider=None) -> tuple:
    """The readout route's bindings of a compiled document, at verification and on every route a result enters by:
    `(selected, readout, full_primitive, comparator)` -- the readout it selects (`semiclassical` with its evidence, or
    `coherent`), the full-board primitive's evidence, and the hybrid's bound census (checked against its pool). A band
    policy's `P` binds against ForShor's printed export; `provider` (a tree's `pp_provider.TreeProvider`) binds against
    the tree's export view (`provider.export_view`) with the provider's own readout evidence and census, and every other
    check, refusal and name is the same. Raises `Refused`, `Incomplete`."""
    from export_v2.readout_overlay import MEASURED_SCHEMA, VERIFIER_PIN, bind_compiled_readout
    af_readout = shave_readout(printed)
    if af_readout:
        from export_v2 import engine
        from export_v2.canon import policy_digest
        check_overflow_binding(printed, overflow_declared(lean_source))
        if af_readout == "semiclassical":
            require_semiclassical_declared(lean_source)
        else:
            refuse_unqualified_design(lean_source)
        check_leaf_binding(printed, leaf_declared(lean_source))
        check_comparator_binding(printed, comparator_declared(lean_source))
        check_aqft_binding(printed, aqft_declared(lean_source))
        check_full_run_binding(lean_source, printed)
        measured_shave_profile(printed)
        if provider is None:
            provider = shave_document(engine.load(), printed, "pp", lean_source)
        if provider.route != "shave" or policy_digest(provider.policy.to_json()) != policy_digest(P.to_json()):
            raise Refused("forshor", "R:shave-binding: the compiled readout names another PhaseProduct policy")
    refuse_awaiting_proofs(provider, printed)
    gated = printed if provider is None else provider.export_view(printed)
    # A printed PhaseProduct leaf is bound on its own (`gate_readout_selections`, `qualification_record`); the readout,
    # coherent and comparator bindings rule on the export without its key, here and at publication.
    compiled_leaf(gated)
    gated = phase_leaf.without_leaf(gated)
    readout = None
    selected = gated.get("submitted_readout")
    if selected == "semiclassical" and (gated.get("schema") == MEASURED_SCHEMA or af_readout == selected):
        require_readout_epoch(model)                        # an operator-side epoch stop is not this policy's fault
        try:
            # Without the full-board primitive's key, as the publisher and the request bind it (bound below).
            readout = (bind_compiled_readout(P, without_primitive(gated), verifier_pin=VERIFIER_PIN,
                                             lean_source=lean_source.encode("utf-8")) if provider is None else
                       provider.readout_evidence(without_primitive(gated), VERIFIER_PIN, lean_source.encode("utf-8")))
        except ValueError as error:
            raise Refused("forshor", str(error)) from error
    elif selected != "coherent" or (gated.get("schema") != "forshor.policy-submission/v1" and af_readout != selected):
        raise Refused("forshor", "missing or mismatched compiled readout selection")
    else:
        # A coherent exponent design was gated and bound by `policy_from_lean`; the coherent gate rules on the rest
        # (without the full-board primitive's key, bound below).
        rest = without_comparator(without_primitive(gated))
        if af_readout:
            rest = without_aqft(rest)
        require_coherent_export(without_full_run(rest) if coherent_full_run(rest) else rest)
    full_primitive = None
    if PRIMITIVE_KEY in gated:
        # catalyticB2 on the full board, bound here; the readout and comparator bindings rule without its key.
        full_primitive = bind_full_board_primitive(gated, lean_source)
        if af_readout:
            check_full_board_primitive_binding(gated, full_board_primitive_declared(lean_source))
            if measured_shave_profile(gated):
                from export_v2 import mapping, pricing
                pricing.price_views(provider, "verification", mapping.DESIGN_DELTA, ["pp", "full"], measured=True,
                                    design={"quotient": gated[FULL_RUN_KEY]["profile"]}, primitive=gated[PRIMITIVE_KEY])
    comparator = None
    if COMPARATOR_KEY in gated:
        # The hybrid's census, design and route, bound to this source and this verifier by its overlay.
        extra = {} if provider is None else {"provider": provider}
        comparator = bind_comparator(P, fallback_rotations(without_primitive(gated), hybrid=True)[0], lean_source, **extra)
        # The AF print binds the selected leaf's synthesis. Its pool must be checked
        # at that synthesis by check_leaf_prices, never against an RS substitute.
        if not (af_readout and LEAF_KEY in printed):
            check_hybrid_pool(P, comparator, gated, **extra)
    # A printed leaf is priced here, on both boards at 1e-2, so the boards' refusals are the verifier's.
    check_leaf_prices(P, printed if provider is None else provider.export_view(printed), comparator, provider)
    return selected, readout, full_primitive, comparator


def qualification_record(P, printed: Dict[str, Any], selected: str, readout, full_primitive, comparator) -> Dict[str, Any]:
    """The `local*Qualification` keys of a readout-route verification: what the selections were, as the verifier
    bound them (`bind_readout_route`), for `publish_verification` to re-derive and compare. The same keys on every
    route. `P` is the policy the catalyst preparation words are made for (`b2_preparation_result`)."""
    out: Dict[str, Any] = {"localReadoutQualification": {"mode": selected, "evidence": readout}}
    if comparator is not None:
        out["localComparatorQualification"] = {"comparator": COMPARATOR_LABEL, "evidence": comparator.evidence}
    if full_primitive is not None:
        out["localFullBoardPrimitiveQualification"] = full_primitive
        if full_primitive["primitive"] == "catalyticB2" and not shave_readout(printed):
            # The PhaseProduct row is repriced with B2, from catalyst preparation words made HERE by the local
            # synthesiser and bound again by the publisher (`b2_preparation.bind`).
            out["localFullBoardPrimitivePreparation"] = b2_preparation_result(P)
    if (rotations := fallback_rotations(printed, hybrid=comparator is not None)[1]):
        # The selection's rotation-fallback families, admitted and named. The price is an expected T count
        # (`export_v2.fallback_overlay`), published as one.
        from export_v2 import fallback_overlay
        out["localFallbackQualification"] = {"sites": rotations, "pricingRule": fallback_overlay.RULE,
                                             "ruleSha256": fallback_overlay.rule_fingerprint(), "publishable": True,
                                             "tKind": "expected"}
    if (leaf := leaf_qualification(printed)) is not None:
        # The PhaseProduct leaf as compiled: priced on the PhaseProduct board (`export_v2.pp_leaf_overlay`) and the full
        # board (`export_v2.full_leaf_overlay`), re-derived and compared by `publish_verification`.
        out["localPhaseLeafQualification"] = leaf
        printed = phase_leaf.without_leaf(printed)
    if (aqft := compiled_aqft_composed(printed)) is not None:  # freeing:C2
        # The driver as compiled, checked by name; priced by `export_v2.aqft_overlay` (reference) or folded into the
        # hybrid's cuts (hybrid). Published with `archive.aqft` once `publish_verification` re-derives this record
        # from the compiled export; a missing or different record is refused (`AQFT_PUBLICATION_REFUSAL`).
        out["localAqftQualification"] = {"driver": aqft, "multiplication": "hybrid" if comparator is not None else "reference"}
    return out


def mirror_stop(envelope: Dict[str, Any], why: Optional[str]) -> Exception:
    """The exception for a mirror envelope that did not give evidence. Decided from the checker's own record, by its class:

    * `rejected` at a stage the checker names: a verdict (`Refused`), except the two resource stops `memory` and `timeout` (`Incomplete`);
    * `incomplete` (a tool failed, or the checker failed on the policy it was given): `Incomplete`, deterministic unless a tool failed;
    * anything else (a record that does not match the policy, the tree, the model or the file it claims to have checked): the mirror's
      evidence is inconsistent with this run, which no change to the policy can fix: a deterministic `Incomplete`, never a refusal."""
    rec = envelope.get("record") if isinstance(envelope, dict) else None
    rec = rec if isinstance(rec, dict) else {}
    if rec.get("verdict") == "incomplete" and isinstance(rec.get("incomplete"), dict):
        info = rec["incomplete"]
        reason = f"the STO mirror's checker stopped at {info.get('stage') or 'a stage'}: {info.get('reason') or 'no reason given'}: {str(info.get('detail') or '')[:400]}".strip(": ")
        return Incomplete("tool" if info.get("kind") == "tool" else "mirror", reason, deterministic=info.get("kind") != "tool")
    rej = rec.get("rejection") if isinstance(rec.get("rejection"), dict) else {}
    if rec.get("verdict") == "rejected" and rej.get("stage"):
        stage = str(rej["stage"])
        reason = f"{rej.get('reason') or why}: {str(rej.get('detail') or '')[:400]}".strip(": ")
        return Incomplete(stage, reason) if stage in INCOMPLETE_STAGES else Refused(stage, reason)
    return Incomplete("mirror", f"the STO mirror's evidence does not match this run ({why or 'no reason given'})", deterministic=True)


def pp_entry_bundle(lean_policy: Optional[str], pp_entry_dir: Optional[Path]) -> Optional[Dict[str, Any]]:
    """The PhaseProduct-board entry the submitted file names (`def phaseProductEntry`), as fetched into `pp_entry_dir`, or
    None when it names none or nothing was fetched. Raises `Refused` (stage `pp-input`) for an entry the archive does not
    have, `Incomplete` when the fetched bundle cannot be read."""
    if lean_policy is None or pp_entry_dir is None:
        return None
    sys.path.insert(0, str(HERE.parent))
    from scripts.ci.policy_source import declared_pp_entry
    from export_v2 import pp_input
    try:
        declared = declared_pp_entry(lean_policy)
    except ValueError as error:                                 # the source gate refuses the same text first
        raise Refused("pp-input", str(error)) from None
    try:
        return pp_input.load(pp_entry_dir, declared)
    except pp_input.PPInputRefused as refusal:
        raise Refused(refusal.stage, refusal.reason) from None
    except pp_input.PPInputUnavailable as error:
        raise Incomplete("tool", str(error)) from None


def pp_row_kind(source: str) -> Dict[str, Any]:
    """The PhaseProduct-row axes of the result `source` declares, read lexically as `publish_verification` archives them:
    the sliced adder, the leaf in lowest terms, and catalyticB2 (declared, or the uniform leaf) as both the full-board
    and the standalone primitive. The verify side's half of `R:pp-input-kind` (`export_v2.pp_input.check_parent`).
    Raises `Refused` for a declaration the source gate refuses."""
    sys.path.insert(0, str(HERE.parent))
    from scripts.ci.policy_source import declared_full_board_primitive
    leaf = _leaf_of_declaration(leaf_declared(source))
    b2 = "catalyticB2" if (leaf is not None and leaf.form == "uniform") or declared_full_board_primitive(source) == "catalyticB2" else None
    overflow = overflow_declared(source)            # shave: the adder style is canonicalised under it
    return {"adder": "sliced" if sliced_declared(source) and overflow is None else None,
            "leaf": leaf.canonical().selection() if leaf is not None and leaf.printed else None,
            "fullPrimitive": b2, "primitive": b2, "overflow": overflow}


def _verify_submission(policy_doc, lean_policy, summary, login, url, token, tree, workdir, forshor_tree,
                       stage_timeout, mirror_timeout, run_mirror_fn, python, qualify_readout, qualify_primitive,
                       publishing, log, deadline=None, pp_entry_dir=None):
    deadline = deadline or Deadline()
    each = stage_timeout or 7200          # the longest one ForShor command may run (the job's Lean budget when it is given)
    from export_v2 import engine, epoch
    from export_v2.canon import policy_digest
    from export_v2.evidence import run_mirror, stomirror_from_envelope
    from export_v2.readout_overlay import VERIFIER_PIN as READOUT_PIN
    from publish_v2 import HOUSE_HANDLE
    if qualify_readout and (lean_policy is None or (url and not publishing)):
        # `publishing`: `run_intake` verifies and publishes in ONE trusted run, so there the publisher URL is the
        # publisher it is about to publish to. A bare `--qualify-readout --no-publish` still touches no network.
        raise Refused("format", "the semiclassical readout is checked from Policy.lean, and only a run that publishes takes a publisher URL")
    if qualify_primitive and (lean_policy is None or url):
        # NO publishing arm, deliberately, and this is the difference from readout. The standalone primitive route
        # does not publish (`scripts/ci/policy_source._SELECTOR_CAUSES`, `docs/CLI.md`), the
        # recorded qualification receipts carry `localOnly: true` / `publishable: false`, and the site contract has no
        # field for a primitive price on either the row or the panel -- so there is no publisher to talk to and a URL
        # is refused outright rather than silently ignored.
        raise Refused("format", "primitive qualification is local only and requires Policy.lean")
    check_summary(summary, lean_policy)                         # a rule of the summary file first: cheap, and not a verdict on the policy
    eng = engine.load()
    model = epoch.model_of()
    if login.lower() == HOUSE_HANDLE:                           # the reserved handle, before any compute (also offline)
        raise ReservedHandle(f"the handle {HOUSE_HANDLE} is reserved for planner policies")
    if url:
        state = request_json(url.rstrip("/") + "/v2/state", token)
        policy_name(state, login)
        if state["model"] != model:
            raise ModelMismatch(f"live epoch {state['epoch']} was built for a different model than this checkout's; not publishing")

    pp_bundle = pp_entry_bundle(lean_policy, pp_entry_dir)     # before any Lean: an unknown entry is refused at once
    printed = None
    if lean_policy is not None:                                 # a Lean submission: ForShor builds it, its printed document is the policy
        log("ForShor's lexical gate, build and printed document (the submitted Lean file) ...")
        policy_doc, printed = policy_from_lean(eng, lean_policy, forshor_tree, workdir, timeout=each,
                                               **({"qualify_readout": True} if qualify_readout else {}),
                                               **({"qualify_primitive": True} if qualify_primitive else {}),
                                               **({"deadline": deadline} if math.isfinite(deadline.remaining()) else {}))
    policy_json = normalise(policy_doc)
    digest = policy_digest(policy_json)
    board = "ptp" if policy_json["mode"] == eng.tables.TRIPLE else "pp"
    if pp_bundle is not None:
        from export_v2 import pp_input
        try:
            pp_input.check_parent(pp_bundle, digest=digest, mode=policy_json["mode"], route="policy",
                                  kind=None if qualify_primitive else pp_row_kind(lean_policy))
        except pp_input.PPInputRefused as refusal:
            raise Refused(refusal.stage, refusal.reason) from None
    P = eng.tables.Policy.from_json(policy_json)
    primitive = None
    if qualify_primitive:
        if PRIMITIVE_KEY in printed:
            require_primitive_epoch(model)                      # an operator-side epoch stop is not this policy's fault
            primitive = bind_qualified_primitive(P, printed, lean_policy)
            pass
        else:
            # No selector in the compiled export IS the default: `.rossSelinger` stamps nothing, so this is the plain
            # coherent policy and is checked and priced exactly as an ordinary submission is.
            require_coherent_export(printed)
    readout = selected = full_primitive = comparator = None
    comparator_bound = None
    # freeing:F2 begin
    ptp_option = qualify_readout and board == "ptp"          # a PhaseTripleProduct leaf or B2: no measured arm (`export_v2.ptp_route`)
    # freeing:F2 end
    if qualify_readout and not ptp_option:
        selected, readout, full_primitive, comparator_bound = bind_readout_route(P, printed, lean_policy, model)
        comparator = comparator_bound.evidence if comparator_bound is not None else None
    from export_v2 import point_rule
    general = point_rule.policy_rule(policy_json) == GENERAL_POINTS
    reused = None
    if pp_bundle is not None:
        from export_v2 import pp_input
        reused = pp_input.reusable_envelope(pp_bundle, policy_json, model, board)
    if reused is not None:
        # The PhaseProduct entry's own evidence for this very policy (checked again below like any envelope): the mirror,
        # or the non-dyadic kernel ladder, is not run a second time for a design built on it.
        log(f"policy {digest[:12]}: the mirror evidence of PhaseProduct entry {pp_bundle['id'][:12]}, which holds this policy ...")
        envelope = reused
    elif general:
        # A table on a non-dyadic point is not the STO mirror's (its contract has `validPoint?`): ForShor's kernel
        # checks it in the submission's own build (`board_check`), and `board_ladder` pins the ladder.
        no_kernel = general_points_planned(policy_json, printed, forshor_tree)
        if no_kernel is not None:
            raise Refused("points", no_kernel)
        if printed is None:
            import policy_to_template as ptt
            log("ForShor's build and printed document (its kernel checks the non-dyadic tables) ...")
            printed = forshor_build(Path(forshor_tree), ptt.template_text(P, "ForShor"), workdir, each, deadline=deadline)
        log(f"policy {digest[:12]} ({policy_json['mode']}, {len(policy_json['bands'])} bands): ForShor's kernel check on "
            "non-dyadic points, with the Python cross-check ...")
        envelope = general_kernel_envelope(policy_json, printed, Path(forshor_tree), workdir, tree, each, log=log, deadline=deadline)
    else:
        log(f"policy {digest[:12]} ({policy_json['mode']}, {len(policy_json['bands'])} bands): the Lean mirror at exact widths ...")
        envelope = _run_mirror_or_incomplete(run_mirror_fn or run_mirror, policy_json, board, tree, workdir / "evidence", deadline,
                                             timeout=mirror_timeout, python=python, stage_timeout=stage_timeout, fast=True)   # `fast`: skip the interpreted report stage, see run_mirror
    mirror, why = stomirror_from_envelope(envelope, policy_json, model, board)
    if mirror is None:
        raise mirror_stop(envelope, why)
    if general != (mirror.get("pointRule") == GENERAL_POINTS):
        raise RuntimeError("the evidence's point rule is not the policy's")
    log("  accepted by ForShor's kernel (board_check, board_ladder); the Python cross-check agrees" if general
        else "  accepted by the STO mirror")

    if readout is not None:
        forshor = None
        log("  verified the compiled readout and checked its reference arithmetic census")
    elif primitive is not None:
        # A standalone primitive proof claims no coherent IR agreement: `forshor_record` prices the document's own IR
        # against the coherent single-run cost, and a primitive export's phase sites are not that circuit.
        forshor = None
        log(f"  bound the compiled {primitive['primitive']} primitive on the {primitive['board']} board (local qualification only)")
    elif lean_policy is not None and overflow_declared(lean_policy) == "shave":
        # policy_from_lean checked the internal-borrow IR. There is no grow-mode IR to price.
        forshor = None
    elif printed is not None and str(printed.get("schema", "")).startswith("forshor.ptp-"):
        log("  ForShor kernel-checked the PhaseTripleProduct policy (it has no IR, so the row carries no ForShor record)")
        forshor = None
    elif printed is not None:
        # A coherent hybrid's record attests the reference `ir` and the bands, as for any coherent document; the hybrid's
        # own keys are bound by `bind_comparator` above, so the record's export gate rules on the document without them.
        bare = without_primitive(printed) if full_primitive is not None else printed
        bare = phase_leaf.without_leaf(bare)
        recorded = without_comparator(bare) if comparator is not None else bare
        forshor = forshor_record(eng, P, without_full_run(recorded) if coherent_full_run(recorded) else recorded,
                                 READOUT_PIN if qualify_readout else model["forshor"]["pin"])
        log("  ForShor policy-verified")
    elif forshor_tree and P.mode == eng.tables.PAIR and max(b.table.k for b in P.bands) <= MAX_FORSHOR_K:
        log("ForShor's build and printed document ...")
        import policy_to_template as ptt
        printed = forshor_build(Path(forshor_tree), ptt.template_text(P, "ForShor"), workdir, each, deadline=deadline)
        forshor = forshor_record(eng, P, printed, model["forshor"]["pin"])
        log("  ForShor policy-verified")
    else:
        forshor = None
        log("no ForShor check (" + ("PhaseTripleProduct" if P.mode != eng.tables.PAIR else "no ForShor checkout given" if not forshor_tree else f"k above {MAX_FORSHOR_K}") + ")")
    if comparator is not None:
        log(f"  bound the compiled HRS-PP-hybrid census ({comparator['verdict']}) through the comparator overlay")
    if general:
        require_general_kernel(eng, P, printed, mirror["kernel"])
    out = {"schema": VERIFICATION_SCHEMA, "digest": digest, "mode": policy_json["mode"], "board": board, "policy": policy_json, "printed": printed,
           "envelope": envelope, "forshor": forshor, "model": model, "login": login, "createdAt": _now()}
    if general:
        out["pointRule"] = GENERAL_POINTS
    if pp_bundle is not None:
        from export_v2 import pp_input
        out[pp_input.RECEIPT_KEY] = pp_input.receipt(pp_bundle, ["mirror"] if reused is not None else [])
    # freeing:F2 begin
    if ptp_option:
        from export_v2 import ptp_route
        require_primitive_epoch(model)                       # an operator-side epoch stop is not this policy's fault
        out.update(ptp_route.qualification_record(P, printed, lean_policy))
    elif qualify_readout:
    # freeing:F2 end
        out.update(qualification_record(P, printed, selected, readout, full_primitive, comparator_bound))
    if qualify_primitive:
        # `primitive` is the DEFAULT name when the export named no selector, so the receipt states the default
        # explicitly rather than leaving a reader to infer it from an absent key.
        from export_v2.primitive_overlay import DEFAULT_PRIMITIVE
        out["localPrimitiveQualification"] = {"primitive": primitive["primitive"] if primitive else DEFAULT_PRIMITIVE,
                                              "evidence": primitive}
    if lean_policy is not None:                                 # what the archive stores; the publish job compares it with the file at the PR's head commit
        out.update(leanSource=lean_policy, leanSha256=hashlib.sha256(lean_policy.encode()).hexdigest())
        if (sliced := sliced_binding(lean_policy)) is not None:   # the bit-sliced adder: the declaration, bound to the file it was read from
            out[SLICED_KEY] = sliced
    if summary is not None:                                     # data only: nothing above read it, so it cannot have changed the digest or the verdict
        raw = summary.encode("utf-8")
        out.update(summarySource=summary, summarySha256=summary_tex.sha256(raw), summaryBytes=len(raw))
    return out


def prepare_receipt_path(path: Path, *other_paths: Optional[Path]) -> None:
    if path.is_symlink() or any(other is not None and path.resolve() == other.resolve() for other in other_paths):
        raise ValueError("the verification receipt needs a separate, non-symlink output path")
    if path.exists():
        try:
            old = json.loads(path.read_text())
        except (OSError, ValueError):
            old = None
        if not isinstance(old, dict) or old.get("schema") != VERIFICATION_SCHEMA:
            raise ValueError(f"not replacing an unrelated file at {path}; choose a fresh verification output path")
        path.unlink()


def write_receipt(path: Path, verification: Dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as f:
        temp = Path(f.name)
        try:
            f.write(json.dumps(verification) + "\n")
            f.close()
            temp.replace(path)
        finally:
            temp.unlink(missing_ok=True)


def archive_policy_rules() -> Dict[str, str]:
    import archive_policy
    return archive_policy.DUPLICATE_RULES


def declared_pp_entry_of(v: Dict[str, Any]) -> Optional[str]:
    """The PhaseProduct-board entry a verification's source names (`policy_source.declared_pp_entry`), or None. Raises
    `Refused` for a declaration the source gate refuses."""
    source = v.get("leanSource")
    if not isinstance(source, str):
        return None
    sys.path.insert(0, str(HERE.parent))
    from scripts.ci.policy_source import declared_pp_entry
    try:
        return declared_pp_entry(source)
    except ValueError as error:
        raise Refused("pp-input", str(error)) from None


def publish_verification(v: Dict[str, Any], *, login: str, pull: int, url: str, token: str, workdir: Path, head_sha: Optional[str] = None, run_id: Optional[str] = None,
                         organizer_baseline: Optional[str] = None, archive_commit: Optional[str] = None, archive_view: Optional[Callable[[], Any]] = None,
                         archive_write: Optional[Callable[..., Dict[str, Any]]] = None, qualified_in_run: bool = False,
                         origin: Optional[Any] = None,
                         log: Callable[[str], None] = lambda s: print(s, flush=True)) -> Dict[str, Any]:
    """Price and publish a verification (`verify_submission`'s output, possibly produced by another job). No Lean runs here and nothing in `v` is trusted: the policy's digest, the
    mirror's envelope (against this checkout's model and the policy), the printed document and ForShor's record are all checked again, and the handle and epoch against the live
    publisher. Raises `Refused`, `ReservedHandle`, `ModelMismatch`.

    `origin` (an `export_v2.receipt_origin.ReceiptOrigin`) is how a receipt this process did NOT produce establishes a
    trusted origin: the publisher re-derives the verification identity from its own checkout and re-fetches the
    artifact the receipt's `ciVerification` stamp names. Without one, the receipt route refuses a qualified readout
    exactly as before.

    `archive_write` is called with the verification AND the result kind this run established -- `readout`, `primitive`
    and `design`, and `comparator` for a hybrid only: `archive_policy.KIND_DEFAULT`'s axes. It is keyword-only for everything after the
    verification, so an axis the archive gains later arrives here as a new keyword and not as a positional shift."""
    from export_v2 import engine, epoch, receipt_origin, request
    from export_v2.canon import policy_digest
    from export_v2.evidence import EvidenceStore
    from export_v2.readout_overlay import MEASURED_SCHEMA
    # A tree submission is published and ranked as a band policy is: this function, with the tree's PhaseProduct
    # provider where a policy's own is. Its record is re-checked first (`tree_route.publish.check_record`); everything
    # after that -- the gates, the bindings, the request, the archive -- is the policy's, on the tree's export view.
    provider = checked = None
    if isinstance(v, dict) and v.get("route") == "tree":
        provider, checked = _tree_context(v, login)
        refuse_awaiting_proofs(provider, v["printed"])
    printed = v.get("printed") if provider is None else provider.export_view(v["printed"])
    # shave begin -- an ancilla-free document is re-bound to its verified source (the gate refuses it by name until the pin ships the lowerer)
    overflow = overflow_declared(v["leanSource"]) if isinstance(v.get("leanSource"), str) else None
    check_overflow_binding(printed if provider is None else v["printed"], overflow)
    # shave end
    # A qualified measured document THIS RUN's trusted verifier produced is priced on the measured path below
    # (`qualified_in_run`, set only by `run_intake`, which just ran the verifier itself).
    #
    # Production publishes through `--publish-from`, where `qualified_in_run` is false by construction. A receipt vouches
    # for nothing by itself, and it does not have to. `scripts/ci/policy_publication.js:96-98` already stamps the trusted `ciVerification` receipt into the
    # file this route is handed, and `receipt_origin.establish` turns that stamp into a proof by re-deriving the
    # verification identity HERE and re-fetching the artifact it names: the receipt is held to that comparison and
    # vouches for nothing itself. So the standing rule is kept in spirit and sharpened -- the inputs come from the
    # trusted GitHub run (the artifact) and this checkout (the fingerprint), and a receipt that is not that artifact is
    # refused by name. The comparison shows where the receipt came from, not that its content is right: the gates
    # below (the Lean file declares the readout the export carries, the export is the one the file declares) still rule.
    measured = isinstance(printed, dict) and (printed.get("schema") == MEASURED_SCHEMA or
                                             (overflow == "shave" and shave_readout(printed) == "semiclassical"))
    trusted_origin = None
    # freeing:F3 begin
    from export_v2 import ptp_route as _ptp_origin
    # freeing:F3 end
    if "localReadoutQualification" in v or measured or _ptp_origin.needs_origin(v, printed):
        if not qualified_in_run and origin is None:
            raise Refused("format", "a semiclassical readout receipt is published only from the trusted verification run that produced it, and this receipt does not come from one")
        if not qualified_in_run:
            try:
                trusted_origin = receipt_origin.establish(v, head_sha=head_sha, run_id=run_id, pull=pull, origin=origin)
            except receipt_origin.OriginMismatch as error:
                raise Refused("origin", str(error)) from error
            except receipt_origin.OriginUnavailable as error:
                # The trusted artifact did not answer. That is the publisher's fault, not the policy's: stage
                # `publisher` is in `scripts/ci/notify_submitters.js` LIMIT_STAGES, reported as incomplete/limits.
                raise Incomplete("publisher", str(error)) from error
            log(f"  trusted origin: artifact {trusted_origin['artifact']} of run {trusted_origin['runId']} "
                f"attempt {trusted_origin['runAttempt']}, at this checkout's verification fingerprint")
    # RETAINED, and NOT lifted with the source gate. The standalone primitive route does
    # not publish: the recorded qualification receipts carry
    # `localOnly: true` / `publishable: false`, and the published ROW's field set is closed and names no primitive
    # price or its kind -- transcribed into this repository as `SITE_ROW_FIELDS` in
    # `export_v2/pytests/test_design_price_plumbing.py`, where the publisher's validators are shown to REJECT an
    # unrecognised row key rather than ignore it. So a primitive-bearing row cannot be represented, let alone ranked.
    # (The PANEL half is not the blocking one: an optional primitive block on a policy panel
    # is contract-valid and validated. The route does not publish because the qualifying harness never publishes.)
    # Both halves are guarded, because either alone would be enough to publish a standalone price as if it were the
    # plain one: the receipt's qualification key AND the compiled selector.
    #
    # This was written beside the blanket readout refusal it branched on, which the trusted-origin establishment
    # above later replaced. The two are independent -- readout origin vs primitive
    # publishability -- so both survive, in their original relative order. The primitive route gains no origin arm
    # because it never publishes at all.
    if "localPrimitiveQualification" in v:
        raise Refused("format", "primitive qualification is local only; publishing is not enabled")
    aqft = None
    if "localAqftQualification" in v or (isinstance(printed, dict) and AQFT_KEY in printed):
        # A driver qualified by the readout route is published (the reference multiplication's `fullRun.aqft`,
        # the hybrid's cuts on the hybrid) with `archive.aqft`. The receipt's record is never the proof: it must equal the
        # driver re-derived here from the compiled export, and the request re-prices it.
        qualification = v.get("localAqftQualification")
        if not isinstance(qualification, dict) or not isinstance(printed, dict) or AQFT_KEY not in printed:
            raise Refused("format", f"{AQFT_PUBLICATION_REFUSAL}: {AQFT_RECEIPT_UNQUALIFIED}")
        aqft = compiled_aqft_composed(printed)  # freeing:C2
        multiplication = "hybrid" if printed.get(COMPARATOR_KEY) == COMPARATOR_LABEL else "reference"
        if qualification != {"driver": aqft, "multiplication": multiplication}:
            raise Refused("format", f"{AQFT_PUBLICATION_REFUSAL}: {AQFT_RECEIPT_MISMATCH}")
    # A full-board primitive qualified on the readout route (`localFullBoardPrimitiveQualification`) is published on
    # the full board as `fullRun.primitive`: catalyticB2, and adaptiveB3 on the ancilla-free lowering, which builds
    # the AF-B3 kick form. Any other primitive-bearing document keeps the standing refusal.
    # A document naming both the catalyticB2 selector and a PhaseProduct leaf, or a malformed leaf, is refused by name
    # before anything else reads it.
    compiled_leaf(printed)
    full_primitive = pp_preparation = None
    # freeing:F3 begin
    # A PhaseTripleProduct `.catalyticB2` (`export_v2.ptp_route`): bound to the source and priced on the triple board as the
    # option it is; the full-board binding below is PhaseProduct's and never sees it.
    from export_v2 import ptp_leaf_overlay, ptp_route
    ptp_selection = ptp_preparation = None
    if (ptp_leaf_overlay.is_ptp_document(printed) or ptp_route.is_af_document(printed)) and ptp_route.involved(v, printed):
        from export_v2 import engine as _ptp_engine
        try:
            ptp_policy = _ptp_engine.load().tables.Policy.from_json(normalise(v["policy"]))
        except Exception as error:      # a hand-edited receipt's policy is no policy: a refusal, not a crash
            raise Refused("format", ptp_route.STANDING_REFUSAL) from error
        ptp_selection, ptp_preparation = ptp_route.bind_publication(v, printed, ptp_policy)
        printed = without_primitive(printed)
    # freeing:F3 end
    if isinstance(printed, dict) and PRIMITIVE_KEY in printed:
        qualification = v.get("localFullBoardPrimitiveQualification")
        if not isinstance(qualification, dict) or not isinstance(v.get("leanSource"), str):
            raise Refused("format", "primitive qualification is local only; publishing is not enabled")
        declared = full_board_primitive_declared(v["leanSource"])
        if declared is None:
            raise Refused("format", "primitive qualification is local only; publishing is not enabled")
        check_full_board_primitive_binding(printed, declared)
        check_full_board_primitive_beside_composed(printed)  # freeing:C3
        if bind_full_board_primitive(printed, v["leanSource"]) != qualification:
            raise Refused("forshor", f"{FULL_BOARD_PRIMITIVE_MISMATCH}: the receipt's full-board primitive evidence is not "
                                     "the one re-derived from the compiled export and the source")
        try:
            from export_v2 import request as _request
            full_primitive = _request.full_primitive_of(printed)
        except ValueError as error:
            raise Refused("format", str(error)) from error
        pp_preparation = None
        if full_primitive["backend"] == "catalytic-b2" and overflow != "shave":
            from export_v2 import b2_preparation
            try:
                from export_v2 import engine as _engine
                pp_preparation = b2_preparation.bind(v.get("localFullBoardPrimitivePreparation"),
                                                     provider or _engine.load().tables.Policy.from_json(normalise(v["policy"])))
            except ValueError as error:
                raise Refused("forshor", str(error)) from error
        printed = without_primitive(printed)
    # A PhaseProduct leaf qualified on the readout route (`localPhaseLeafQualification`) is published on every
    # PhaseProduct and full panel (`panel.leaf`, `fullRun.leaf`) with `archive.leaf`. The receipt's record is never the
    # proof: it must equal the record re-derived here from the compiled export, and the export's leaf must be the one the
    # source declares. Every gate below rules on the export without its key.
    leaf = None
    declares_leaf = isinstance(v.get("leanSource"), str) and getattr(
        _leaf_of_declaration(leaf_declared(v["leanSource"])), "printed", False)
    if "localPhaseLeafQualification" in v or (isinstance(printed, dict) and LEAF_KEY in printed) or declares_leaf:
        if not ((isinstance(printed, dict) and LEAF_KEY in printed) or declares_leaf) \
                or not isinstance(v.get("leanSource"), str):
            raise Refused("format", f"{LEAF_PUBLICATION_REFUSAL}: the receipt carries a leaf qualification for an export "
                                    "that names no leaf, or no submitted Lean source")
        bound = check_leaf_binding(printed, leaf_declared(v["leanSource"]))
        check_leaf_beside(printed)
        if v.get("localPhaseLeafQualification") != leaf_qualification(printed):
            raise Refused("format", f"{LEAF_PUBLICATION_REFUSAL}: the receipt's localPhaseLeafQualification is not the "
                                    "record re-derived from the compiled export")
        leaf = bound.canonical().selection()                 # the archive's leaf axis names the ceiling in lowest terms
        printed = phase_leaf.without_leaf(printed)
    # A synthesis-method selection (fallback, mixed fallback, direct) is published, as an expected T (`request` splits it
    # off and prices it at DESIGN_DELTA as `fullRun.expected`). What the split cannot name is refused here, by name, before
    # anything is priced. Its resolved per-site methods are this result's synthesis axis in the archive.
    synthesis_hybrid = isinstance(printed, dict) and COMPARATOR_KEY in printed
    from export_v2.fallback_overlay import duplicate_key as _synthesis_key
    # freeing:G2 begin
    if isinstance(printed, dict) and printed.get("submitted_readout") == "coherent":
        from export_v2.coherent_synthesis import duplicate_key as _synthesis_key      # the exponent site, when the design names it
    # freeing:G2 end
    synthesis_key = _synthesis_key(fallback_rotations(printed, hybrid=synthesis_hybrid)[1], hybrid=synthesis_hybrid)
    hybrid = "localComparatorQualification" in v or (isinstance(printed, dict) and any(k in printed for k in HYBRID_EXPORT_KEYS))
    if hybrid:
        # The hybrid's refusal is lifted on the VERIFIER route and here: a hybrid qualified by the readout route
        # is published as `fullRun.hybrid` with `archive.comparator`, its full-board row at 1e-2 only and its
        # PhaseProduct rows at all four deltas (`request.build_hybrid_request`).
        qualification = v.get("localComparatorQualification")
        if not isinstance(qualification, dict) or qualification.get("comparator") != COMPARATOR_LABEL \
                or not isinstance(qualification.get("evidence"), dict):
            raise Refused("format", f"{COMPARATOR_PUBLICATION_REFUSAL}: {COMPARATOR_RECEIPT_UNQUALIFIED}")
    # The bit-sliced adder is re-read here from the verified source, never taken from the receipt: the receipt must carry
    # the declaration exactly when the file declares it, naming that file's sha256 (a receipt that disagrees is not what
    # the verifier job produced). It is priced on the pp and full boards of a PhaseProduct band policy, beside the coherent
    # run, the semiclassical readout, the QFT design and the composed design; beside anything else it is refused by name.
    sliced = sliced_binding(v["leanSource"]) if isinstance(v.get("leanSource"), str) else None
    if (SLICED_KEY in v) != (sliced is not None) or (sliced is not None and v[SLICED_KEY] != sliced):
        raise Refused("format", f"{SLICED_PUBLICATION_REFUSAL}: {SLICED_RECEIPT_MISMATCH}")
    if overflow == "shave":
        # The source still binds the receipt. AF replaces the adder rather than charging both implementations.
        sliced = None
    if sliced is not None:
        for key, present, what in (("tree", provider is not None, "a tree"), ("leaf", leaf is not None, "a PhaseProduct leaf"),
                                   ("hybrid", hybrid, "the HRS-PP-hybrid comparator"),
                                   ("aqft", aqft is not None, "an approximate-QFT driver"),
                                   ("full-primitive", full_primitive is not None, "the full-board primitive"),
                                   ("synthesis", synthesis_key is not None, "a synthesis method")):
            # freeing:D1 begin
            # The hybrid, the driver, catalyticB2 and a tree are priced under the option (rows D1, D2, D5, D3).
            if present and not (key in ("hybrid", "aqft", "tree") or (key == "full-primitive" and full_primitive.get("backend") == "catalytic-b2")
                                or (key == "leaf" and (leaf.get("form") if isinstance(leaf, dict) else getattr(leaf, "form", None))
                                    in ("rotations", "uniform", "cma"))):
            # freeing:D1 end
                raise Refused("format", f"R:sliced-{key}: a sliced adder is not priced beside {what}")
        check_sliced_beside(printed)
    # freeing:I1 begin
    # The scratch negation is read from the verified document (a tree: its printed tree) and bound to the verified source, never taken
    # from the receipt. It is priced on the single-product board of a plain coherent band policy or tree (`export_v2.negation_overlay`);
    # beside any other option it is refused by name.
    from export_v2 import negation_overlay
    try:
        negation = negation_overlay.binding(
            {"negation": "scratch" if provider.raw["scratch_negation"] else "oneQubit"} if provider is not None else printed,
            v["leanSource"] if isinstance(v.get("leanSource"), str) else None)
    except ValueError as error:
        raise Refused("forshor", str(error)) from error
    if overflow == "shave":
        negation = None
    if negation is not None:
        try:
            negation_overlay.check_request(
                negation, readout=bool(measured), hybrid=True if hybrid else None,
                aqft=aqft, full_primitive=full_primitive, fallback=True if synthesis_key is not None else None, leaf=leaf,
                sliced=sliced, design=True if (not measured and not hybrid and isinstance(printed, dict)
                                               and coherent_full_run(printed)) else None)
        except ValueError as error:
            raise Refused("forshor", str(error)) from error
    # freeing:I1 end
    # The ordinary export gates rule on the document without the hybrid's keys and its design (both bound below by
    # `bind_comparator`; the design is the hybrid's, never converted as a reference design), as on the verifier route;
    # every other document is gated exactly as before.
    gated = request.hybrid_gated(printed) if hybrid and isinstance(printed, dict) else without_aqft(printed)
    profile = measured_shave_profile(gated) if measured else None
    if measured and profile is None:
        # The measured route's own document gate, then the fail-closed conversion (by name).
        require_legacy_export(check_measured_full_run_export, gated)
    # A coherent reference export naming the exponent design (`check_coherent_full_run_export`), converted by the
    # coherent converter and priced on the coherent run by `qft_overlay` (`pricing.price_views`, `design=` at
    # DESIGN_DELTA). A hybrid's design (the exponent family beside the coherent readout included) is the hybrid's own,
    # bound by `bind_comparator` and priced by the comparator overlay, never converted here.
    coherent_design = not measured and not hybrid and coherent_full_run(printed)
    if coherent_design:
        check_coherent_full_run_export(printed)
        gated = without_full_run(printed)
    if profile is not None:
        selection, design = profile, {"quotient": {"profile": profile["profile"]}}
    else:
        selection, design = compiled_full_run(gated, measured=True) if measured else (
            compiled_full_run(printed) if coherent_design else (None, None))
    if isinstance(printed, dict):
        # The route picks the checker, as `policy_from_lean` already does at the compile step: a measured export
        # carries the readout loop the coherent checker exists to refuse, and its full-run selection is ruled on by
        # the measured gate and `compiled_full_run` above.
        if not measured:
            require_coherent_export(gated)
        elif selection is None:
            # No selection converted. With no key this passes; with a key and no converter in this checkout, the
            # standing refusal names it -- a selection is never priced as the readout-only default.
            require_legacy_export(check_no_full_run_export, gated)
    if isinstance(v.get("leanSource"), str):
        # The receipt's two source fields must agree before the gates below are trusted: they rule on `leanSource`, while
        # `archive_policy.archive_policy` compares BOTH fields against the file at the pull request's head commit. If they
        # disagree, the gate's verdict is about text that is not the submission. The archive refuses that too, but only
        # when the publish job runs with `--archive`; nothing checked it on the `archive_write=None` route. Lifted from
        # `request.rehearse_qualified_request`, whose docstring forbids giving it a production caller: the CHECK moves
        # here, the trusted-source comparison stays in `archive_policy`.
        if isinstance(v.get("leanSha256"), str) and v["leanSha256"] != hashlib.sha256(v["leanSource"].encode()).hexdigest():
            raise Refused("format", "the verification's Lean source does not match its own digest")
        if measured:
            # The Lean file must declare the readout the export carries (the coherent branch below has
            # `refuse_unqualified_design` for the reverse): the verifier job builds a measured export only for a file that
            # declares it, so a receipt pairing one with a file that does not is not what that job produced.
            require_semiclassical_declared(v["leanSource"])
            # The selection must be the one this source declares (an inconsistent receipt is refused here,
            # by name, before anything is priced or archived).
            check_full_run_binding(v["leanSource"], printed)
            check_kick_beside(printed)      # freeing:H3
        elif coherent_design or (hybrid and coherent_full_run(printed)):
            # The exponent design (on the reference multiplier or the hybrid) must be the one this source declares,
            # beside the coherent readout.
            check_full_run_binding(v["leanSource"], printed)
            if not coherent_design_declared(v["leanSource"]):
                raise Refused("format", f"{FULL_RUN_BINDING_REFUSAL}: the export names a coherent exponent design and the "
                                        "file does not declare one beside the coherent readout")
        else:
            try:
                if check_legacy_full_run_source(v["leanSource"]):
                    raise ValueError(f"{FULL_RUN_PRICED_WITH_READOUT}, and this verification does not carry it")
            except ValueError as error:
                raise Refused("format", str(error)) from error
        if not measured:
            # The same precedent as `policy_from_lean`: a qualified measured submission declares the readout it
            # compiled (`submittedDesign ... readout := .semiclassical`), which is what qualification is for. The
            # refusal stays byte-identical for every ordinary submission.
            refuse_unqualified_design(v["leanSource"])
        check_comparator_binding(printed, comparator_declared(v["leanSource"]))
        check_aqft_binding(printed, aqft_declared(v["leanSource"]))
    eng = engine.load()
    model = epoch.model_of()
    if provider is None and v.get("schema") != VERIFICATION_SCHEMA:
        raise Refused("format", "not a policy verification")
    if v.get("login") != login:
        raise Refused("format", "the verification was made for another handle")
    carried = [k for k in ("summarySource", "summarySha256", "summaryBytes") if k in v]
    if carried:                                                 # all three or none, and the text is checked again here: the artifact is data, not a verdict
        text = v.get("summarySource")
        if len(carried) != 3 or not isinstance(text, str) or check_summary(text, v.get("leanSource")) is not None \
                or v["summarySha256"] != summary_tex.sha256(text.encode("utf-8")) or v["summaryBytes"] != len(text.encode("utf-8")):
            raise Refused("summary", "the verification's summary is inconsistent")
    if v.get("model") != model and not (provider is not None and v.get("model") is None):
        raise ModelMismatch("the verification was made under another model than this checkout's")
    state_of = lambda: request_json(url.rstrip("/") + "/v2/state", token)
    state = state_of()
    policy_name(state, login)                                   # the reserved handle
    if state["model"] != model:
        raise ModelMismatch(f"live epoch {state['epoch']} was built for a different model than this checkout's; not publishing")

    policy_json = normalise(v["policy"])
    # A tree's identity is its printed tree's (`tree_route.verify.digest_of`), checked by `check_record`.
    digest = policy_digest(policy_json) if provider is None else v["digest"]
    if digest != v.get("digest"):
        raise Refused("format", "the verification's policy does not match its digest")
    board = "ptp" if policy_json["mode"] == eng.tables.TRIPLE else "pp"
    # freeing:D4 begin
    # (a PhaseTripleProduct policy takes the option: priced on its own board)
    # freeing:D4 end
    # Never let a prior pass in the workdir vouch for a different verification.
    store = EvidenceStore(envelope=v.get("envelope"))
    mirror, why = store.stomirror(policy_json, model, board)
    if mirror is None:
        raise Refused("mirror", f"the mirror evidence does not hold for this policy: {why}")
    if provider is None:
        if mirror.get("pointRule") == GENERAL_POINTS:
            require_general_kernel(eng, eng.tables.Policy.from_json(policy_json), printed, mirror["kernel"])
        ev = workdir / "evidence"
        ev.mkdir(parents=True, exist_ok=True)
        with exclusive_attempt(ev / ".mirror.lock"):
            (ev / f"{digest[:16]}.policy.json").write_text(json.dumps(policy_json, indent=1, ensure_ascii=False))
            (ev / f"{digest[:16]}.evidence.json").write_text(json.dumps(v["envelope"], indent=1, ensure_ascii=False))
    P = eng.tables.Policy.from_json(policy_json)
    printed = v.get("printed") if provider is None else provider.export_view(v["printed"])
    # Rebuild from the original print, before stripping the leaf for the readout proof.
    price_provider = provider
    if overflow == "shave" and provider is None:
        price_provider = shave_document(eng, printed, board, v["leanSource"])
        if policy_digest(normalise(price_provider.policy.to_json())) != digest:
            raise Refused("forshor", "R:shave-binding: the printed bands do not match the verified policy")
    compiled = printed                                          # what the pricer binds: the full-board primitive included
    # freeing:F3 begin
    if full_primitive is not None or ptp_selection is not None:
    # freeing:F3 end
        printed = without_primitive(printed)
    if leaf is not None:                                        # and the PhaseProduct leaf, which the request binds again
        printed = phase_leaf.without_leaf(printed)
    if measured:
        require_readout_epoch(model)                            # before the binding, for the same reason as in verify
    readout = (bind_measured_readout(v, P, printed, stored=not qualified_in_run, provider=price_provider)
               if measured else None)
    comparator = None
    if hybrid:
        # The receipt's hybrid evidence is never the proof: it must equal what the overlay re-derives here from the
        # compiled export and the submitted source (as the readout's is), and a hybrid row is new, so its readout names
        # the current pair.
        from export_v2 import readout_pins
        if not isinstance(v.get("leanSource"), str):
            raise Refused("format", f"{COMPARATOR_PUBLICATION_REFUSAL}: a hybrid result needs the submitted Lean source")
        hybrid_document = fallback_rotations(printed, hybrid=True)[0]
        bound = bind_comparator(P, hybrid_document, v["leanSource"], **({"provider": price_provider} if price_provider else {}))
        if bound is None or json.loads(json.dumps(bound.evidence)) != v["localComparatorQualification"]["evidence"]:
            raise Refused("forshor", f"{COMPARATOR_PUBLICATION_REFUSAL}: {COMPARATOR_RECEIPT_MISMATCH}")
        hybrid_readout = readout
        if readout is not None:
            # The hybrid route binds the document without its rotation backends (`fallback_rotations`) and with the
            # driver's cuts restated (`aqft_folded`), as `bind_comparator` does, so its readout evidence hashes that
            # document; the receipt's own readout (re-derived above) is the compiled document's.
            from export_v2.readout_overlay import VERIFIER_PIN as READOUT_PIN, bind_compiled_readout
            hybrid_readout = (bind_compiled_readout(P, aqft_folded(hybrid_document), verifier_pin=READOUT_PIN,
                              lean_source=v["leanSource"].encode("utf-8")) if price_provider is None else
                              price_provider.readout_evidence(aqft_folded(hybrid_document), READOUT_PIN,
                                                        v["leanSource"].encode("utf-8")))
        if readout is not None and (readout_pins.is_recorded(readout) or hybrid_readout != bound.evidence.get("readout")):
            raise Refused("forshor", f"{COMPARATOR_PUBLICATION_REFUSAL}: {request.HYBRID_NEEDS_CURRENT_READOUT}")
        comparator = json.loads(json.dumps(bound.evidence["selection"]))
    forshor = None
    if readout is not None:
        # A measured proof claims no coherent IR agreement: `forshor_record` prices the document's own IR against the
        # coherent single-run cost, and a measured export's IR is the readout round. `_build_request` refuses a request
        # that carries both.
        log("  verified the compiled readout and checked its reference arithmetic census")
    elif price_provider is not None:
        # A tree has no IR for `forshor_record` to price: its Lean model's price is in the record
        # (`tree_route.verify`, `leanModel`), checked against the evaluated one by the verifier.
        pass
    elif printed is not None and not str(printed.get("schema", "")).startswith("forshor.ptp-"):
        # A coherent hybrid's record attests the reference `ir` and the bands, as on the verifier route (and a coherent
        # reference design's, the exponent family beside the coherent readout, on the document without its key).
        forshor = forshor_record(eng, P, gated, model["forshor"]["pin"])
    elif printed is not None:
        # threshold, k and the table itself, band by band (as `forshor_record` does for PhaseProduct): two tables of one k are told apart
        if [(b.threshold, b.table.k, b.table.digest) for b in policy_from_ptp_document(eng, printed).bands] != [(b.threshold, b.table.k, b.table.digest) for b in P.bands]:
            raise Refused("forshor", "the bands ForShor printed are not the submitted bands (the PhaseTripleProduct document in the verification, re-checked at publication)")
    head_sha = head_sha or hashlib.sha1(digest.encode()).hexdigest()
    run_id = run_id or str(int(dt.datetime.now(dt.timezone.utc).timestamp()))
    submitted_at = _now()
    pr_url = f"https://github.com/{REPO}/pull/{pull}"
    evaluation_key = hashlib.sha256(f"{head_sha}:{run_id}:{pull}".encode()).hexdigest()
    metadata = {"headSha": head_sha, "pullRequestUrl": pr_url, "githubLogin": login, "runId": run_id, "submittedAt": submitted_at, "evaluationKey": evaluation_key}

    # Production: the accepted ids and the archive commit are the `submission-results` branch's (`archive_view`, as publish_v2 reads it). A local
    # rehearsal has no such branch: the accepted ids are the publisher's own ledger plus this submission.
    archive = archive_commit or (archive_view()[1] if archive_view else _published_archive_commit(url, token))
    accepted_now = archive_view or (lambda: (sorted(set(state_of().get("submissionIds", [])) | {head_sha}), archive))

    via = {} if price_provider is None else {"provider": price_provider}

    def price(primitive_from: Optional[str] = None) -> Dict[str, Any]:
        # `primitive_from` is the earlier archived copy of this policy that this one is a variant of, as the archive
        # step reported it: the request must then carry only the boards the archive entry claims (`archive_policy`).
        # None is every ordinary submission, and `_build_request` then builds exactly what it always built.
        accepted = [head_sha, primitive_from] if primitive_from else [head_sha]
        if comparator is not None:
            from export_v2.comparator_overlay import VERIFIER_PIN as COMPARATOR_PIN
            # The hybrid pricer re-binds the comparator (and, measured, the readout) itself, as the measured one does.
            return request.build_hybrid_request(policy_json, compiled=compiled, verifier_pin=COMPARATOR_PIN, **via,
                                                lean_source=v["leanSource"].encode("utf-8"), model=model, store=store,
                                                head_sha=head_sha, pull_number=pull, github_login=login, run_id=run_id,
                                                submitted_at=submitted_at, evaluated_at=submitted_at, archive_commit=archive,
                                                accepted_ids=accepted, number=0, evaluation_key=evaluation_key,
                                                base_generation="", forshor=forshor, primitive_from=primitive_from, **({"pp_preparation": pp_preparation} if pp_preparation is not None else {}),
                                                # freeing:D1 begin
                                                **({"sliced": sliced} if sliced is not None else {}),
                                                # freeing:D1 end
                                                log=log)
        if readout is not None:
            from export_v2.readout_overlay import VERIFIER_PIN
            # The measured pricer re-binds the evidence and re-converts the compiled selection itself, so the design
            # it prices is the one `compiled_full_run` gave the archive; a document that names none prices on the
            # readout-only pipeline, bit for bit.
            from export_v2.readout_pins import is_recorded
            return request.build_measured_request(policy_json, compiled=compiled, verifier_pin=VERIFIER_PIN, **via,
                                                  **({"sliced": sliced} if sliced is not None else {}),
                                                  stored_evidence=readout if is_recorded(readout) else None,
                                                  lean_source=v["leanSource"].encode("utf-8"), model=model, store=store,
                                                  head_sha=head_sha, pull_number=pull, github_login=login, run_id=run_id,
                                                  submitted_at=submitted_at, evaluated_at=submitted_at, archive_commit=archive,
                                                  accepted_ids=accepted, number=0, evaluation_key=evaluation_key,
                                                  base_generation="", primitive_from=primitive_from, **({"pp_preparation": pp_preparation} if pp_preparation is not None else {}), log=log)
        # freeing:F3 begin
        if ptp_selection is not None:
            return ptp_route.build_primitive_request(
                policy_json, selection=ptp_selection, preparation=ptp_preparation, model=model, store=store, head_sha=head_sha, **via,
                pull_number=pull, github_login=login, run_id=run_id, submitted_at=submitted_at, evaluated_at=submitted_at,
                archive_commit=archive, accepted_ids=accepted, number=0, evaluation_key=evaluation_key, base_generation="",
                forshor=forshor, primitive_from=primitive_from, log=log)
        # freeing:F3 end
        if full_primitive is not None:
            # The coherent reference run with a full-board primitive (no hybrid), priced by the same builder with the
            # selector threaded to the full board, and with the coherent exponent design when one is declared
            # (`full_board_primitive.project_reference` prices both in one census and one division of the pool), and with the
            # approximate-QFT driver when one is declared (`aqft_primitive`'s coherent projection). It fails closed: anything
            # else the document names that this call would not pass on is refused by name.
            unpassed = [what for what, present in (
                ("a synthesis method", synthesis_key is not None),
                ("a full-run selection other than the coherent exponent design", selection is not None and not coherent_design))
                if present]
            if unpassed:
                # freeing:audit-fix B3 -- the one pairing the archive now keys (`archive_policy.MIXED_T_KIND`) that this route still does not price keeps its name
                prefix = "R:primitive-synthesis: " if unpassed[0] == "a synthesis method" else ""
                raise Refused("format", f"{prefix}catalyticB2 on the coherent reference run is not priced beside {unpassed[0]}")
            return request._build_request(policy_json, model=model, store=store, head_sha=head_sha, pull_number=pull,
                                          github_login=login, **via, run_id=run_id, submitted_at=submitted_at,
                                          evaluated_at=submitted_at, archive_commit=archive, accepted_ids=accepted,
                                          number=0, evaluation_key=evaluation_key, base_generation="", forshor=forshor,
                                          primitive_from=primitive_from, full_primitive=full_primitive, **({"pp_preparation": pp_preparation} if pp_preparation is not None else {}),
                                          **({"full_run": selection} if coherent_design else {}),
                                          # the driver beside the primitive on the coherent run (`aqft_primitive`'s coherent projection)
                                          **({"aqft": request.aqft_of(printed)} if aqft is not None else {}),
                                          # freeing:D5 begin
                                          **({"sliced": sliced} if sliced is not None else {}),
                                          # freeing:D5 end
                                          log=log)
        return request.build_request(policy_json, model=model, store=store, head_sha=head_sha, pull_number=pull, github_login=login, run_id=run_id, **via,
                                     submitted_at=submitted_at, evaluated_at=submitted_at, archive_commit=archive, accepted_ids=accepted, number=0,
                                     evaluation_key=evaluation_key, base_generation="", forshor=forshor, primitive_from=primitive_from, log=log,
                                     # Only a coherent exponent design passes a selection, so every other call is unchanged
                                     **({"full_run": selection} if coherent_design else {}),
                                     **({"compiled": compiled if leaf is not None else printed}
                                        if aqft is not None or leaf is not None else {}),
                                     **({"sliced": sliced} if sliced is not None else {}),
                                     **({"negation": negation} if negation is not None else {}))      # freeing:I1

    priced_by = price

    def price(primitive_from: Optional[str] = None) -> Dict[str, Any]:  # noqa: F811
        # A pricer's named refusal (`R:<id>: ...`, e.g. `full_board_primitive`'s `R:primitive-global-synthesis`) is the
        # submitter's refusal, reported as one; any other error stays the job's own failure.
        try:
            return priced_by(primitive_from)
        except Refused:
            raise
        except ValueError as error:
            if not str(error).startswith("R:"):
                raise
            raise Refused("format", str(error)) from error

    sent: Dict[str, Any] = {}

    def send(payload: Dict[str, Any]) -> Dict[str, Any]:
        if organizer_baseline:
            for priced in payload["priced"]:
                priced["row"]["organizerBaseline"] = organizer_baseline
        sent["payload"] = payload                              # the last attempt is the one that was accepted
        return request_json(url.rstrip("/") + "/v2/publish", token, payload)

    archived = None
    if archive_write is not None:                               # the policy joins the archive first: the publisher wants its head among the accepted ids
        # The archive records WHICH RESULT was published, on every axis
        # `archive_policy.KIND_DEFAULT` admits, and this call is where those values are. Until now it passed none of
        # them, so a published MEASURED submission was archived as a LEGACY entry -- which `entry_kind` reads as the
        # coherent readout. Three consequences, in the one record that is kept forever: the wrong readout was
        # recorded; the design was not recorded at all (nothing else can record it -- the ledger row has no field for
        # one -- transcribed here as `SITE_ROW_FIELDS` in
        # `export_v2/pytests/test_design_price_plumbing.py`); and `plan_readout_variant` compared the variant against
        # the default it is not, so your own measured and coherent copies of one policy were a repeat rather than the
        # variant pair the planner was built for.
        #
        # The two values come from THIS function, already checked, rather than being re-derived from `v` at the CLI:
        # `measured` is the compiled document's own schema and `bind_measured_readout` has re-derived its evidence,
        # and `design` is what `compiled_full_run` converted the full-run selection to -- the same object `price()`
        # hands the publisher, so the archive and the board cannot disagree about which result was priced.
        #
        # `primitive` is None, deliberately rather than by omission: the standalone primitive route does not
        # publish and its refusal above fires before this line, so no primitive value exists HERE to pass. It is
        # named explicitly so the axis is visibly considered; `archive_policy`'s module docstring states the rule.
        #
        # A REFUSAL WRITES NOTHING. The request is priced HERE, before the entry is written, so every
        # refusal pricing can raise -- e.g. `build_measured_request`'s unconditional `check_no_full_run_export` for a
        # receipt whose document names a selection its own source does not -- is raised with the archive untouched.
        # The recovery loop below then reuses this request instead of pricing again. Only the order moves: the request
        # carries `archive` (the commit read above) and `[head_sha]`, not the archive write, and every attempt
        # still replaces both from `accepted_now` before sending.
        price_with = price
        template = price_with()
        price = lambda: template                                # noqa: E731
        planned: Dict[str, Any] = {}

        def check_variant(variant: Dict[str, Any]) -> None:
            # The planned variant is priced BEFORE the entry is written (`archive_policy.write_policy`'s `check`): a
            # full-only variant the pricing refuses leaves no archive entry behind.
            priced_variant = price_with(variant["primitiveFrom"]) if variant.get("primitiveFrom") else template
            if variant.get("boards") is not None and sorted(variant["boards"]) != sorted(priced_variant["submission"]["boards"]):
                raise Incomplete("publisher", f"the archive entry occupies the boards {sorted(variant['boards'])} but the "
                                              f"request prices {sorted(priced_variant['submission']['boards'])}")
            planned["template"] = priced_variant

        # freeing:archive-axes begin -- the archive axes the priced request determines beyond the ones bound above (`negation`, `steps`):
        # without them a scratch-negation or catalytic-steps policy would be archived with the keys of its plain twin
        import archive_policy as ap_axes
        request_axes = ap_axes.axes_of_request(template) if hasattr(ap_axes, "axes_of_request") else {}
        # freeing:archive-axes end
        # The PhaseProduct-board entry an order-finding design is built on, read from the verified source (the archive
        # compares that source with the file at the head commit): `archive_policy.write_policy` refuses an order-finding
        # design without one, and one without a design (R:pp-input-*).
        pp_entry = declared_pp_entry_of(v)
        archived = archive_write(v, readout="semiclassical" if measured else "coherent",
                                 # freeing:F3 begin
                                 # the archived primitive is the one the selection names: catalyticB2 with its preparation
                                 # words, or the primitive a triple-board or ancilla-free selection declares (the probe
                                 # reprices the PhaseProduct row too, with no preparation words)
                                 primitive="catalyticB2" if pp_preparation is not None else
                                 primitive_overlay_name(ptp_selection) if ptp_selection is not None else
                                 primitive_overlay_name(full_primitive)
                                 if full_primitive is not None and (overflow == "shave"
                                                                    or full_primitive.get("backend") == "adaptive-b3") else None,
                                 design=design,
                                 # freeing:F3 end
                                 **({"comparator": comparator} if comparator is not None else {}),
                                 **({"synthesis": synthesis_key} if synthesis_key is not None else {}),
                                 **({"full_primitive": primitive_overlay_name(full_primitive)} if full_primitive is not None else {}),
                                 **({"aqft": aqft} if aqft is not None else {}),
                                 **({"adder": "sliced"} if sliced is not None else {}),
                                 **({"route": "tree"} if provider is not None else {}),
                                 **({"leaf": leaf} if leaf is not None else {}),
                                 # freeing:archive-axes begin
                                 **({"negation": request_axes["negation"]} if "negation" in request_axes else {}),
                                 **({"steps": request_axes["steps"]} if "steps" in request_axes else {}),
                                 # freeing:archive-axes end
                                 **({"overflow": request_axes["overflow"], "shave_digest": request_axes["shave_digest"]}
                                    if "overflow" in request_axes else {}),          # shave
                                 **({"pp_entry": pp_entry} if pp_entry is not None else {}), check=check_variant)
        # The archive entry says which boards this submission occupies: your own earlier copy priced the other way keeps
        # the boards both results price alike, so this one is a variant of it and enters the full board alone. The
        # request is priced again with that earlier entry named (`primitiveFrom`) so it carries the same boards; only a
        # variant pays for the second pricing, and an ordinary submission keeps the request built above, byte for byte.
        if "template" in planned:
            template = planned["template"]
        elif archived.get("primitiveFrom"):                     # a writer that planned without calling `check`
            template = price_with(archived["primitiveFrom"])
        if archived.get("boards") is not None and sorted(archived["boards"]) != sorted(template["submission"]["boards"]):
            raise Incomplete("publisher", f"the archive entry occupies the boards {sorted(archived['boards'])} but the request prices {sorted(template['submission']['boards'])}")
        log(f"archived {archived['path']} on submission-results ({archived['commit'][:12]})" if archived["added"] else f"already archived: {archived['path']}")
        for repeat in archived.get("duplicates") or []:
            kind = "same_participant" if repeat["sameParticipant"] else "other_participant"   # a repeat the rules allow (archive_policy.DUPLICATE_RULES): identified here, published like any other
            log(f"duplicate-policy: same policy as {repeat['policyId'][:12]} by {repeat['login']} (PR #{repeat['pull']}, {str(repeat['createdAt'])[:10]}); "
                f"published anyway (rule: {kind}={archive_policy_rules()[kind]})")
    result = publish_v2_with_recovery(metadata, model, state_of, price, accepted_now, send)
    if archived is not None:
        result["archive"] = archived
    result["policy"] = {"digest": digest, "headSha": head_sha, "login": login, "pull": pull, "mode": policy_json["mode"],
                        **({"route": "tree"} if provider is not None else {}), "stoMirror": True, "forshorPolicy": bool(forshor)}
    # The publication record the trusted publish job uploads as `publication-result.json` (`./forshor status` and `watch` read it): which snapshot, which row, which boards.
    priced = (sent.get("payload") or {}).get("priced") or []
    result.update({"schema": PUBLICATION_SCHEMA, "kind": "policy", "name": (priced[0]["row"]["name"] if priced else None),
                   "boards": sorted({p["board"] for p in priced})})
    return result


REFUSALS_SHAVE_PENDING = ("the ancilla-free lowering (`submittedOverflow := .shave`) is not offered on the tree board at this "
                          "verifier pin yet")


def _tree_context(v: Dict[str, Any], login: str) -> tuple:
    """`(provider, checked)` of a tree's verification record: the record re-checked from nothing it claims
    (`tree_route.publish.check_record`: the printed tree, the mirror, the board rules, the bands' policy-check evidence and
    the kernel proofs of the PhaseProduct board's Q, the widths and the full board's Q), and the tree's PhaseProduct
    provider, which carries those proofs to its panels. Raises `Refused`, `ModelMismatch`."""
    from export_v2 import epoch, pp_provider
    from export_v2.evidence import EvidenceStore
    from tree_route import publish as tree_publish

    model = epoch.model_of()
    if v.get("login") != login:
        raise Refused("format", "the verification was made for another handle")
    if v.get("model") is not None and v.get("model") != model:
        raise ModelMismatch("the verification was made under another model than this checkout's")
    source = v.get("leanSource")
    if not isinstance(source, str) or v.get("leanSha256") != hashlib.sha256(source.encode()).hexdigest():
        raise Refused("format", "the verification's Lean source does not match its own digest")
    # shave begin -- an ancilla-free tree (COMPAT A5): offered once the pin ships `.shave` on the PhaseProduct board, then
    # re-checked from nothing it claims (`tree_publish.check_shave_record`) and priced by its bound `ShavedTreeProvider`
    if v.get("route_variant") == "shave":
        from scripts.ci import policy_source as _ps
        if "pp" not in _ps.shave_boards():
            raise Refused("forshor", "R:shave-pending: " + REFUSALS_SHAVE_PENDING)
        try:
            checked = tree_publish.check_shave_record(v, model=model, store=EvidenceStore(envelope=v.get("envelope")))
        except tree_publish.TreeRefused as refusal:
            raise Refused(refusal.stage, refusal.detail) from None
        return checked["provider"], checked
    # shave end
    try:
        checked = tree_publish.check_record(v, model=model, store=EvidenceStore(envelope=v.get("envelope")))
    except tree_publish.TreeRefused as refusal:
        raise Refused(refusal.stage, refusal.detail) from None
    return pp_provider.TreeProvider(checked["raw"], proofs=checked), checked


def publish_tree_verification(v: Dict[str, Any], *, login: str, pull: int, url: str, token: str, **kw) -> Dict[str, Any]:
    """Price and publish a tree submission's verification (`tree_route.verify`): `publish_verification`, which takes a
    tree's record on the path a policy's takes, with the tree's PhaseProduct provider as the only difference."""
    if not (isinstance(v, dict) and v.get("route") == "tree"):
        raise Refused("format", "not a tree verification record")
    kw.setdefault("workdir", Path(tempfile.gettempdir()))
    return publish_verification(v, login=login, pull=pull, url=url, token=token, **kw)


def run_intake(policy_doc: Any, *, lean_policy: Optional[str] = None, login: str, pull: int, url: str, token: str, tree: Path, workdir: Path,
               head_sha: Optional[str] = None, run_id: Optional[str] = None, forshor_tree: Optional[Path] = None,
               stage_timeout: Optional[int] = None, mirror_timeout: int = 7200, archive_commit: Optional[str] = None,
               archive_view: Optional[Callable[[], Any]] = None, summary: Optional[str] = None,
               run_mirror_fn: Optional[Callable[..., Dict[str, Any]]] = None, python: str = sys.executable,
               qualify_readout: bool = False,
               log: Callable[[str], None] = lambda s: print(s, flush=True)) -> Dict[str, Any]:
    """The pipeline above, verify then publish in one call. Returns the publisher's result. Raises `Refused`, `ReservedHandle`, `ModelMismatch`.

    This is the ONE route that may publish a qualified measured readout: the verification `publish_verification` rules
    on is the one this call's own trusted verifier just produced, not a receipt handed in from elsewhere."""
    v = verify_submission(policy_doc, lean_policy=lean_policy, summary=summary, login=login, url=url, token=token, tree=tree, workdir=workdir, forshor_tree=forshor_tree,
                          stage_timeout=stage_timeout, mirror_timeout=mirror_timeout, run_mirror_fn=run_mirror_fn, python=python, log=log,
                          qualify_readout=qualify_readout, publishing=True)
    return publish_verification(v, login=login, pull=pull, url=url, token=token, workdir=workdir, head_sha=head_sha, run_id=run_id,
                                archive_commit=archive_commit, archive_view=archive_view, qualified_in_run=qualify_readout, log=log)


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--policy", type=Path, help="a policy as site policy JSON (the pack's format)")
    ap.add_argument("--lean-policy", type=Path, help="a submitted Policy.lean (ForShor's PolicyTemplate format); needs --forshor-tree. Exactly one of --policy, --lean-policy and --publish-from")
    ap.add_argument("--summary", type=Path, help="the optional summary.tex that goes with --lean-policy: checked against the shared rules (evaluation/summary_tex.py), carried "
                    "in the verification and archived verbatim. It is never compiled or run")
    ap.add_argument("--no-publish", action="store_true",
                    help="verify only (the reserved handle, ForShor's gate and build, the STO mirror, ForShor's check) and write a verification file; nothing is priced, nothing is "
                         "sent, no publisher or token is needed. This is `./forshor check`, and the untrusted half of CI")
    ap.add_argument("--verification-out", type=Path, help="with --no-publish: where to write the verification (default: WORKDIR/verification.json)")
    ap.add_argument("--qualify-readout", action="store_true", help="compile PhaseProduct readout at the operational verifier pin. With --no-publish this is local only and takes no "
                    "publisher URL; with a publisher URL and --pull it verifies and publishes in one trusted run (the only route that may publish a measured readout)")
    ap.add_argument("--qualify-primitive", action="store_true", help="LOCAL ONLY, and it never publishes: compile and price a standalone synthesis primitive (catalyticB2, adaptiveB3) on the PhaseProduct or PhaseTripleProduct board, at the primitive rule's own pinned verifier. Requires --no-publish and --lean-policy, and takes no publisher URL; the result gets no score and the publisher refuses it")
    ap.add_argument("--organizer-baseline", choices=["baseline-gpt", "baseline-claude", "baseline-gpt-6.2-sol", "baseline-claude-opus-5-5", "baseline-gpt-6.2-sol-medium", "baseline-claude-opus-5-5-medium"], help="Display identity assigned by trusted publication CI")
    ap.add_argument("--publish-from", type=Path, help="price and publish a verification written by --no-publish (the trusted half of CI): no Lean runs, and everything in it is checked again")
    ap.add_argument("--trusted-origin", action="store_true", help="with --publish-from, in the trusted publish job only: establish where the receipt came from by re-deriving this "
                    "checkout's verification identity and re-fetching the artifact the receipt's ciVerification stamp names (needs GH_TOKEN, and only when a receipt actually "
                    "carries a qualified readout). Without it a qualified readout receipt is refused, as it always was")
    ap.add_argument("--login", required=True, help="the submitter's GitHub handle (the PR author)")
    ap.add_argument("--pull", type=int, help="the pull request number (not needed with --no-publish)")
    ap.add_argument("--head-sha", help="the PR head commit (40 hex); default: derived from the policy")
    ap.add_argument("--run-id")
    ap.add_argument("--tree", type=Path, help="the built Lean tree for the STO mirror, at the epoch's pins (not needed with --publish-from)")
    ap.add_argument("--forshor-tree", type=Path, help="a built ForShor checkout (copied per run); omit to skip the ForShor check of a JSON policy; required for a Lean policy")
    ap.add_argument("--publisher-url", default=os.environ.get("PUBLISHER_URL"), help="with --no-publish: optional, checks the handle and the epoch against the live publisher first")
    ap.add_argument("--workdir", type=Path, default=Path("intake-work"))
    ap.add_argument("--archive", type=Path, help="a checkout of the `submission-results` branch (as publish_v2.py reads it; needs GH_TOKEN); omit for a local rehearsal. With --publish-from "
                    "the policy is first archived there (Policy.lean, policy.json, verification.json, index entry; pushed to the branch) and then published")
    ap.add_argument("--archive-commit", help="the submission-results commit to record (default: the live snapshot's, read from the published dashboard)")
    ap.add_argument("--pp-entry", type=Path, help="with --lean-policy: the PhaseProduct-board entry the file names (`phaseProductEntry`), as "
                    "`scripts/ci/pp_entry.py fetch` wrote it; its mirror evidence is used for this policy. Omit it and the mirror runs")
    ap.add_argument("--stage-timeout", type=int)
    ap.add_argument("--mirror-timeout", type=int, default=7200)
    ap.add_argument("--out", type=Path, help="write the result JSON here")
    a = ap.parse_args(argv)
    modes = [a.policy is not None, a.lean_policy is not None, a.publish_from is not None]
    if sum(modes) != 1:
        ap.error("give exactly one of --policy, --lean-policy and --publish-from")
    if a.summary is not None and a.lean_policy is None:
        ap.error("--summary goes with --lean-policy (the publish job takes the summary from the verification and the pull request's head commit)")
    if a.qualify_readout:
        if a.lean_policy is None:
            ap.error("--qualify-readout requires --lean-policy")
        if a.no_publish and a.publisher_url:
            ap.error("--qualify-readout with --no-publish is local only: it takes no publisher URL")
    if a.qualify_primitive:
        # Unlike --qualify-readout there is no single-trusted-run publishing arm: the route does not publish, so the
        # flag combination that would publish is refused by the parser rather than later by the publisher.
        if a.qualify_readout:
            ap.error("--qualify-primitive and --qualify-readout are separate qualification routes and do not combine")
        if a.lean_policy is None:
            ap.error("--qualify-primitive requires --lean-policy")
        if not a.no_publish:
            ap.error("--qualify-primitive never publishes: it requires --no-publish")
        if a.publisher_url:
            ap.error("--qualify-primitive is local only: it takes no publisher URL")
    if a.trusted_origin and a.publish_from is None:
        ap.error("--trusted-origin goes with --publish-from: it establishes where a receipt this process did not produce came from")
    if a.publish_from is not None:
        if a.no_publish:
            ap.error("--publish-from publishes: it cannot be combined with --no-publish")
        if not a.publisher_url or a.pull is None:
            ap.error("--publish-from needs --publisher-url (or PUBLISHER_URL) and --pull")
    else:
        if a.tree is None:
            ap.error("--tree is required to verify")
        if not a.no_publish and (not a.publisher_url or a.pull is None):
            ap.error("publishing needs --publisher-url (or PUBLISHER_URL) and --pull; use --no-publish to verify only")
    verification_path = a.verification_out or (a.workdir / "verification.json")
    outputs = {p.resolve() for p in (verification_path if a.no_publish else None, a.out) if p is not None}
    try:
        with ExitStack() as locks:
            for path in sorted(outputs):
                path.parent.mkdir(parents=True, exist_ok=True)
                locks.enter_context(exclusive_attempt(path.with_name(f".{path.name}.lock")))
            return _run_args(a, ap, verification_path)
    except (AttemptBusy, OSError) as e:
        # The other attempt owns the receipt/result. Do not overwrite either one.
        print(json.dumps({"failed": True, "error": str(e)}))
        return 2


def _run_args(a, ap, verification_path):
    if a.no_publish:
        try:
            prepare_receipt_path(verification_path, a.lean_policy, a.policy, a.summary, a.out)
        except (OSError, ValueError) as error:
            ap.error(str(error))
    summary_text = None
    if a.summary is not None:
        data, why = summary_tex.inspect_file(a.summary)
        if why or data is None:
            result = {"refused": True, "stage": "summary", "reason": why or "summary.tex is missing"}
            text = json.dumps(result, indent=1)
            print(text)
            if a.out:
                a.out.write_text(text + "\n")
            return 1
        summary_text = data.decode("utf-8")               # bytes in, bytes out: no newline translation, so the hash is the file's
    token = os.environ.get("PUBLISHER_TOKEN", "local")
    archive_view = (lambda: __import__("publish_v2")._archive_view(a.archive)) if a.archive else None
    archive_write = None
    if a.archive and a.publish_from is not None:
        def archive_write(v, *, readout="coherent", primitive=None, design=None, comparator=None, synthesis=None,
                          full_primitive=None, aqft=None, route=None, adder=None, leaf=None, check=None, pp_entry=None,
                          negation=None, steps=None, overflow=None, shave_digest=None):      # freeing:archive-axes
            # The result kind is the CALLER's: `publish_verification` is the only thing that has checked the compiled
            # document, so it says which result is being archived and this closure only carries it through. The
            # defaults are `archive_policy`'s own (`KIND_DEFAULT`), so a caller that names no axis still writes the
            # legacy coherent entry byte for byte.
            import archive_policy as ap_
            if a.head_sha is None or a.run_id is None:
                raise ap_.ArchiveRefused("archiving needs --head-sha and --run-id")
            token_gh = os.environ["GH_TOKEN"]
            source = ap_.github_source(a.head_sha, token_gh, __import__("publish").request_json)
            summary = ap_.github_summary(a.head_sha, token_gh, __import__("publish").request_json)   # None when the pull request has none
            state = request_json(a.publisher_url.rstrip("/") + "/v2/state", token)
            __import__("publish_v2").reject_retired(state, a.head_sha)
            published = set(state.get("submissionIds", []))   # the heads the publisher has actually published
            return ap_.archive_policy(a.archive, v, login=a.login, pull=a.pull, head_sha=a.head_sha, run_id=a.run_id, source=source, summary=summary, token=token_gh,
                                      published_ids=published, readout=readout, primitive=primitive, design=design,
                                      **({"comparator": comparator} if comparator is not None else {}),
                                      **({"synthesis": synthesis} if synthesis is not None else {}),
                                      **({"full_primitive": full_primitive} if full_primitive is not None else {}),
                                      **({"aqft": aqft} if aqft is not None else {}),
                                      **({"adder": adder} if adder is not None else {}),
                                      **({"route": route} if route is not None else {}),
                                      **({"leaf": leaf} if leaf is not None else {}),
                                      # freeing:archive-axes begin
                                      **({"negation": negation} if negation is not None else {}),
                                      **({"steps": steps} if steps is not None else {}),
                                      # freeing:archive-axes end
                                      **({"overflow": overflow, "shave_digest": shave_digest} if overflow is not None else {}),
                                      **({"check": check} if check is not None else {}),
                                      **({"pp_entry": pp_entry, "retired_ids": set(state.get("retiredSubmissionIds", []))}
                                         if pp_entry is not None else {}))
    try:
        if a.publish_from is not None:
            # The trusted workflow supplies the origin; the receipt never does. `trusted_origin` reads GH_TOKEN only
            # when a fetch actually happens, so an ordinary coherent publication -- which never reaches the origin
            # check -- is unaffected whether the flag is given or not.
            origin = None
            if a.trusted_origin:
                from export_v2 import receipt_origin
                origin = receipt_origin.trusted_origin()
            result = publish_verification(json.loads(a.publish_from.read_text()), login=a.login, pull=a.pull, url=a.publisher_url, token=token, workdir=a.workdir,
                                          head_sha=a.head_sha, run_id=a.run_id, archive_commit=a.archive_commit, archive_view=archive_view,
                                          archive_write=archive_write, organizer_baseline=a.organizer_baseline, origin=origin)
        elif a.no_publish:
            source = a.lean_policy.read_bytes().decode("utf-8") if a.lean_policy else None
            v = verify_submission(json.loads(a.policy.read_text()) if a.policy else None, lean_policy=source, summary=summary_text, login=a.login,
                                  url=a.publisher_url, token=token, tree=a.tree, workdir=a.workdir, forshor_tree=a.forshor_tree, stage_timeout=a.stage_timeout,
                                  mirror_timeout=a.mirror_timeout, **({"qualify_readout": True} if a.qualify_readout else {}),
                                  **({"qualify_primitive": True} if a.qualify_primitive else {}),
                                  **({"pp_entry_dir": a.pp_entry} if a.pp_entry is not None else {}))
            write_receipt(verification_path, v)
            result = {"verified": True, "verification": str(verification_path), "policy": {"digest": v["digest"], "mode": v["mode"], "bands": len(v["policy"]["bands"]),
                      "stoMirror": True, "forshorPolicy": bool(v["forshor"]), "forshorChecked": v["printed"] is not None}}
            if v.get("pointRule") is not None:                  # absent: every point is dyadic, the STO mirror's path
                result["policy"]["pointRule"] = v["pointRule"]
        else:
            result = run_intake(json.loads(a.policy.read_text()) if a.policy else None, lean_policy=a.lean_policy.read_bytes().decode("utf-8") if a.lean_policy else None, summary=summary_text, login=a.login,
                                pull=a.pull, url=a.publisher_url, token=token, tree=a.tree, workdir=a.workdir, head_sha=a.head_sha, run_id=a.run_id, forshor_tree=a.forshor_tree,
                                stage_timeout=a.stage_timeout, mirror_timeout=a.mirror_timeout, archive_commit=a.archive_commit, archive_view=archive_view,
                                **({"qualify_readout": True} if a.qualify_readout else {}))
        code = 0
    except Incomplete as e:
        result, code = {"failed": True, "stage": e.stage, "error": str(e)[:600], **({"deterministic": True} if e.deterministic else {})}, 2
    except (Refused, ReservedHandle, ModelMismatch) as e:
        result, code = {"refused": True, "stage": getattr(e, "stage", type(e).__name__), "reason": getattr(e, "reason", str(e))}, 1
    except __import__("archive_policy").DuplicatePolicy as e:
        result, code = {"refused": True, "stage": "duplicate", "reason": str(e), "duplicateOf": e.duplicate_of}, 1
    except __import__("archive_policy").PPInputRefused as e:
        result, code = {"refused": True, "stage": "pp-input", "reason": str(e)}, 1
    except __import__("archive_policy").ArchiveRefused as e:
        result, code = {"refused": True, "stage": "archive", "reason": str(e)}, 1
    except MemoryError:
        result, code = {"failed": True, "stage": "memory", "error": "memory: the verifier itself ran out of memory. This is not a verdict on the policy."}, 2
    except RecursionError as e:
        # A RuntimeError subclass, but raised by our own code on the policy it was given: the same policy raises it again.
        result, code = {"failed": True, "deterministic": True, "error": f"{DETERMINISTIC_NOTE} {type(e).__name__}: {e}"[:600]}, 2
    except (RetryPublication, RuntimeError, subprocess.SubprocessError, OSError) as e:
        result, code = {"failed": True, "error": f"{type(e).__name__}: {e}"[:600]}, 2
    except Exception as e:
        # An exception of our own code on the policy it was given (a bad value, a missing key, a recursion): running the same policy again raises it again.
        # Never a refusal of the policy, and never "nothing to change": the stop says it is deterministic.
        result, code = {"failed": True, "deterministic": True, "error": f"{DETERMINISTIC_NOTE} {type(e).__name__}: {e}"[:600]}, 2
    text = json.dumps(result, indent=1)
    print(text)
    if a.out:
        a.out.write_text(text + "\n")
    return code


if __name__ == "__main__":
    raise SystemExit(main())

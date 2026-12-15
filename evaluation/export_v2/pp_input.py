"""The PhaseProduct-board entry an order-finding submission takes as its input, on the verify side.

An order-finding submission (a design that re-prices the full order-finding board only: the semiclassical readout, the
HRS-PP-hybrid comparator, a full-run design, an approximate-QFT driver, a synthesis method) names the PhaseProduct-board
entry it builds on in its source, `def phaseProductEntry : String := "<40 hex>"` (`scripts/ci/policy_source.py`,
`declared_pp_entry`). Its policy is that entry's policy, so the facts verified about the policy alone are the entry's
and are not established again:

  * the mirror evidence (the STO mirror at exact widths, or ForShor's kernel record for non-dyadic points), which is bound
    to the policy's digest and its JSON bytes, never to the Lean file (`evidence.stomirror_from_envelope` re-checks it
    against this run's policy and model before it is used, so an envelope for another policy, toolchain or pin is refused);
  * for a tree, the kernel proofs of the PhaseProduct board's Q, the widths and the full board's Q, whose module texts are
    a function of the tree alone (`tree_route.verify`, reused only when this run would write the same text, at the same
    ForShor commit).

What is NOT reused: ForShor's build of the submitted file (the design changes the printed document and its IR), the
design's evaluation tiers, the axiom audit and every binding check of the design.

The CI step `scripts/ci/pp_entry.py fetch` writes the bundle this module reads, from the `submission-results` branch:
`lookup.json` (`LOOKUP_SCHEMA`: the id and whether it was found), and when it was found `entry.json` (the archive index
entry), `verification.json` and `policy.json` (the archived files). The publish job decides the rule again from the
archive itself (`archive_policy.check_pp_input`), so nothing here is the last word: a reuse that the archive does not
back is refused there.
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Dict, List, Optional

LOOKUP_SCHEMA = "forshor.pp-entry-lookup/v1"
#: The receipt key that records the entry and what this run took from it (`{"id", "reused": [...]}`).
RECEIPT_KEY = "ppEntry"
HEAD = re.compile(r"[0-9a-f]{40}")


class PPInputRefused(Exception):
    """The named entry cannot be this submission's input. A verdict on the submission (stage `pp-input`)."""

    stage = "pp-input"

    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


class PPInputUnavailable(Exception):
    """The bundle is missing or unreadable: the runner's problem, never a verdict."""


def load(directory: Optional[Path], declared: Optional[str]) -> Optional[Dict[str, Any]]:
    """The bundle for `declared`, or None when the source names no entry or no bundle was fetched (a local check without
    the archive: nothing is reused and the publish job still decides). Raises `PPInputRefused` when the archive has no
    such entry, `PPInputUnavailable` when the bundle does not describe `declared` or cannot be read."""
    if declared is None or directory is None:
        return None
    directory = Path(directory)
    lookup_path = directory / "lookup.json"
    if not lookup_path.is_file():
        return None
    try:
        lookup = json.loads(lookup_path.read_text())
    except (OSError, ValueError) as error:
        raise PPInputUnavailable(f"the PhaseProduct entry lookup could not be read: {error}") from None
    if not isinstance(lookup, dict) or lookup.get("schema") != LOOKUP_SCHEMA or lookup.get("id") != declared:
        raise PPInputUnavailable(f"the PhaseProduct entry lookup is not for {declared[:12]}")
    if not lookup.get("found"):
        raise PPInputRefused(f"phaseProductEntry names {declared[:12]}, which is not an entry of the PhaseProduct board "
                             "(no archived submission has that id). Submit the PhaseProduct policy first, then name its "
                             "pull request's head commit (R:pp-input-unknown)")
    try:
        bundle = {"id": declared, **{key: json.loads((directory / f"{key}.json").read_text())
                                     for key in ("entry", "verification", "policy")}}
    except (OSError, ValueError) as error:
        raise PPInputUnavailable(f"the archived files of the PhaseProduct entry could not be read: {error}") from None
    if not isinstance(bundle["entry"], dict) or bundle["entry"].get("policy_id") != declared:
        raise PPInputUnavailable(f"the archived index entry is not {declared[:12]}")
    return bundle


def check_parent(bundle: Dict[str, Any], *, digest: str, mode: str, route: str,
                 kind: Optional[Dict[str, Any]] = None) -> None:
    """The entry is on the PhaseProduct board and holds this very policy, priced alike on the PhaseProduct-row axes
    `kind` names (`intake_v2.pp_row_kind`: the adder, the leaf, the full-board and the standalone primitive, the overflow mode), as the
    publish job's `archive_policy.check_pp_input` compares them. Raises `PPInputRefused`."""
    import archive_policy
    entry = bundle["entry"]
    short = bundle["id"][:12]
    if entry.get("board") != "pp" or "pp" not in archive_policy.entry_boards(entry):
        raise PPInputRefused(f"phaseProductEntry names {short}, which has no row on the PhaseProduct board (it is "
                             f"{'a PhaseTripleProduct entry' if entry.get('board') == 'ptp' else 'an order-finding variant of another entry'}); "
                             "name the PhaseProduct entry itself (R:pp-input-board)")
    if archive_policy.entry_route(entry) != route:
        raise PPInputRefused(f"phaseProductEntry names {short}, a {archive_policy.entry_route(entry)} submission, and this is a "
                             f"{route} submission; an order-finding submission takes the same policy (R:pp-input-policy)")
    if entry.get("digest") != digest or entry.get("mode") != mode:
        raise PPInputRefused(f"phaseProductEntry names {short}, whose policy is not this one (digest {str(entry.get('digest'))[:12]}, "
                             f"this policy {digest[:12]}); an order-finding submission keeps the PhaseProduct entry's bands, "
                             "tables and tree exactly and adds only its design (R:pp-input-policy)")
    differ = archive_policy.pp_row_differences(archive_policy.entry_kind(entry), kind) if kind is not None else []
    if differ:
        raise PPInputRefused(f"phaseProductEntry names {short}, which is priced differently on {differ}; an order-finding "
                             "submission takes the PhaseProduct entry as it is and declares the same adder, leaf, "
                             "primitive and overflow mode (R:pp-input-kind)")


def reusable_envelope(bundle: Dict[str, Any], policy_json: Dict[str, Any], model: Dict[str, Any],
                      board: str) -> Optional[Dict[str, Any]]:
    """The entry's mirror envelope when it is evidence for `policy_json` under `model` (the same check every envelope
    gets), else None: the run then establishes the evidence itself."""
    from .evidence import stomirror_from_envelope
    envelope = (bundle.get("verification") or {}).get("envelope")
    if not isinstance(envelope, dict):
        return None
    evidence, _ = stomirror_from_envelope(envelope, policy_json, model, board)
    return envelope if evidence is not None else None


def receipt(bundle: Dict[str, Any], reused: List[str]) -> Dict[str, Any]:
    return {"id": bundle["id"], "reused": sorted(set(reused))}

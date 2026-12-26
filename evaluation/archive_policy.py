"""Archive an accepted policy submission to the `submission-results` branch.

The trusted publish job calls this (through `intake_v2.py --publish-from ... --archive CHECKOUT`) *before* it publishes: the publisher requires the archive's
accepted ids to include the new head commit, and `publish_v2._archive_view` reads them from this branch.

Layout, beside the table-generation archive and independent of it (the v1 index `leaderboard/results.json` is table-generation's: its writer drops any entry
without table results, so policy entries do not go there):

    leaderboard/policy-submissions.json          {"schema": "forshor.policy-archive/v1", "policies": [<entry>, ...]}   sorted by (created_at, policy_id)
    results/policy-submissions/<head>/Policy.lean     the submitted file, byte for byte
    results/policy-submissions/<head>/policy.json     the policy as the boards price it, with its digest
    results/policy-submissions/<head>/verification.json   the verification the publish job checked (mirror envelope and ForShor's printed document)
    results/policy-submissions/<head>/summary.tex     only when the pull request has one: the optional LaTeX summary, byte for byte (never compiled or run);
                                                      the index entry then records `summarySha256`

The summary is held to the same standard as the policy: it must equal the file at `head_sha` on GitHub (fetched through the contents API; no file there means no summary)
AND the verification must carry the same text and hash. A summary on one side only, or two that differ, is refused (stage "archive"), as is one that breaks the rules of
`summary_tex.py`.

`<head>` is the pull request's head commit, which is the submission id on the boards. Writing is idempotent: the same head with the same file is a no-op, and the
same head with a different file -- or the same file priced as a different RESULT -- is refused. The source is not taken from the (untrusted) verification alone:
it must equal the file at `head_sha` on GitHub.

WHICH RESULT AN ENTRY ARCHIVES
------------------------------
One policy can be priced as more than one result. Each way it can be is one axis, each axis is one index key, and each key is ABSENT for the result the engine
prices by default -- so every row already on the branch keeps exactly the keys it was written with and nothing is backfilled (`KIND_DEFAULT`, `entry_kind`):

    readout     "coherent" (the default, absent) or "semiclassical"   -- `export_v2.readout_overlay`
    primitive   absent (the default `rossSelinger`, which stamps nothing into the compiled document) or a key of
                `PRIMITIVE_T_SITE_KIND` -- `export_v2.primitive_overlay`
    design      absent (no QFT design: `reference` and the empty selection are not designs) or the per-family mapping
                that was priced -- `export_v2.qft_overlay`, at `mapping.DESIGN_DELTA` on the full board
                only, the other three deltas being the design-free panels of the same policy that they are
    comparator  absent (the default scratch comparator, which stamps nothing) or the HRS-PP-hybrid comparator selection
                that was priced, `{"comparator", "readout", "approx_ct", "scaled_route", "design"}` (plus `"step3":
                "flag_carry"` when the flag-carry Step 3 was declared; absent otherwise, so no entry moves) -- the
                `evidence.selection` of every full panel's `fullRun.hybrid` and the publish request's `archive.comparator`
                (`export_v2.comparator_overlay`, the full board only, at delta 1e-2 only)
    aqft        absent (no approximate-QFT driver, or the all-exact one, which stamps nothing) or the compiled
                `forshor.aqft-driver/v1` object that was priced -- the publish request's `archive.aqft` (
                `export_v2.aqft_overlay` on the reference multiplication, the hybrid's cuts on the hybrid; the full
                board only, at all four deltas)
    leaf        absent (no PhaseProduct leaf: the default rotations by Ross-Selinger, and the uniform leaf, which is the
                catalyticB2 `fullPrimitive` axis) or the compiled `forshor.phase-leaf/v1` object that was priced -- the
                publish request's `archive.leaf` (`export_v2.pp_leaf_overlay` on the PhaseProduct board and
                `export_v2.full_leaf_overlay` on the full board: the leaf re-prices BOTH boards, so a leaf version of the
                same tables is a variant row of its own, keyed by participant, policy digest and leaf). A
                PhaseTripleProduct policy may carry a leaf too: its entry names the board `ptp` alone, and a participant's
                plain entry and leaf entries of one policy coexist (a leaf declared twice is a repeat)
    adder       absent (the legacy price of a shifted add) or `"sliced"`: the policy declared the bit-sliced adder
                (`def slicedAdd : Bool := true`, `scripts/ci/policy_source.py`) and every panel was priced with it -- the
                publish request's `archive.adder` (`export_v2.sliced_add_overlay`, PhaseProduct only, the pp and full boards,
                all four deltas). A participant may hold a legacy row AND a sliced row of one policy and readout: the adder
                style is part of what a repeat is, so the second price of a policy is not a repeat, and the variant rules
                below apply among rows of one adder style only (the sliced price re-prices BOTH boards, so a sliced row
                shares no board with a legacy one). The sliced adder is archived beside a comparator selection, an aqft
                driver, a full-board primitive or a standalone primitive as well as beside a readout and a QFT design (not
                beside a synthesis method), and for a PhaseTripleProduct policy as an entry of its own board
    negation    absent (the default price of a negation) or `"scratch"`: the policy declared the one-qubit scratch negation.
                Recorded only when set (`KIND_DEFAULT_EXT`, `AXIS_BOARD_EXT`: tables of their own, so the three tables above
                keep their contents); it prices every board, so a participant may hold a default row and a scratch-negation
                row of one policy and the variant rules apply among rows of one negation style only, as for the adder
    steps       absent, or the catalytic phase-product steps a COMPOSED row was priced with (freeing:A1/C2/C3/H7/E1,
                `export_v2.steps_compose`): `{step: {"backend": "catalytic", "max_error": <the declared ceiling>}}` for each of
                Steps 1, 2, 4, 5 that is catalytic. Recorded only when set (`KIND_DEFAULT_EXT`): the steps are priced on the
                full order-finding run alone (`AXIS_BOARD_EXT`: "full"), and the request names them nowhere but in its panels, so
                a hybrid, a driver, a catalyticB2 or an expected price with steps was the same archive key as the one
                without. The plain measured reference run's own steps (`readout_qft_overlay`, before the composer) record nothing,
                as they never did. `steps_of_request` reads the key off the request's panels.
    overflow    absent (the default grow lowering) or `"shave"`: the policy declared the ancilla-free PhaseProduct
                (`def submittedOverflow : Shor.OverflowMode := .shave`, `export_v2.shave_provider`), which re-prices every board.
                Recorded only when set (`KIND_DEFAULT_EXT`), with `shaveCanonicalDigest` beside it; such an entry never records an
                adder style or a negation (both are canonicalised to the default), and `pp_row_differences` compares it

`intake_v2.publish_verification` passes all three at the archive call site, `comparator` when, and only when, it
publishes a hybrid, and `aqft` when, and only when, it publishes a driver (so every other call is the one it has always been). Before that it passed none, so a published MEASURED
submission was archived as a legacy -- i.e. COHERENT -- entry.

A PRIMITIVE QUALIFICATION IS NOT ARCHIVED, AND THAT IS THE DESIGN
-----------------------------------------------------------------
The `primitive` key above is for a PUBLISHED primitive-bearing submission. It is NOT for a primitive QUALIFICATION, which is
local-only by design and can never reach this module at all:

  * `intake_v2.publish_verification` refuses any receipt carrying `localPrimitiveQualification`, and any compiled document carrying `submitted_primitive`, and that
    refusal fires BEFORE `archive_write` is called (`test_the_primitive_refusal_fires_before_the_archive_is_written`);
  * `--qualify-primitive` requires `--no-publish`, while `archive_write` is wired on `--publish-from` alone, so the two flag sets do not intersect
    (`test_the_cli_refuses_to_publish_a_primitive_qualification`).

DO NOT ADD A LOCAL-ONLY ARCHIVE-WRITE PATH. The absence of one is not missing architecture; it is the route keeping the promise it has always made (the receipts
carry `localOnly: true` / `publishable: false`, and the published row's closed field set -- `SITE_ROW_FIELDS` in `export_v2/pytests/test_design_price_plumbing.py` --
names no primitive price, which the publisher's validators reject rather than ignore). This note exists because the opposite reading has had
to be corrected three times already in this release -- a default-off gate read as "no publication path", a closed enum read as "not expressible", a `staging_*`
filename read as "awaiting deployment". A conservative guard is not a gap. `primitive` and its `tKind` stay exactly as written: unused they cost nothing,
and they are correct the day a primitive-bearing submission is published.

The archive is the ONLY durable record of the design and the primitive. The ledger row cannot carry either: the published row's field set is CLOSED -- an
unrecognised key is rejected, not ignored -- and it names neither (the field set is transcribed into this
repository as `SITE_ROW_FIELDS` in `export_v2/pytests/test_design_price_plumbing.py`), and `mapping.row_of` copies no such key -- yet `mapping.ranked_price_of` now ranks the QFT
projection's own T and qubits, so a design-bearing row would carry the projection's numbers with nothing naming the design. The compiled selection itself is
archived verbatim inside `verification.json` (`printed.submitted_full_run` / `submitted_primitive`); the index key is what makes it findable, comparable and
visible to the variant rules below, which is what the `readout` key is for too.

WHAT AN ENTRY NEVER RECORDS
---------------------------
An entry says WHICH result was archived; it has never carried the number, and `check_entry` refuses one that does (`BARE_PRICE_KEYS`). That is not tidiness:
`adaptiveB3`'s T is an UNCONDITIONAL EXPECTED value, not a bound, and `catalyticB2`'s is deterministic. `primitive_overlay` makes the two structurally
uncollapsible -- no bare `T` field, `tKind` plus exactly one of `tDeterministic` / `tExpectedAdaptive` (`primitive_overlay.py:212-217`). A bare `T` on an index
entry would undo that here, in the one place the result is kept forever. So a primitive-bearing entry records `tKind` -- the overlay's own per-site axis, under
the overlay's own name (the per-site axis keeps the short key because it is the one that is structurally enforced and reaches
production) -- and no number at all. `write_policy` admits the axes above and nothing else.
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import subprocess
import sys
from pathlib import Path
from typing import Any, Callable, Collection, Dict, List, Optional

sys.path.insert(0, str(Path(__file__).resolve().parent))
import summary_tex  # noqa: E402

BRANCH = "submission-results"
INDEX_PATH = "leaderboard/policy-submissions.json"
INDEX_SCHEMA = "forshor.policy-archive/v1"
DIR = "results/policy-submissions"
SOURCE_PATH = "TableGeneration/Submission/Policy.lean"
SUMMARY_PATH = summary_tex.SUMMARY_PATH
REPOSITORY = "zapatacomputing/forshor-submissions"
HEAD = re.compile(r"[0-9a-f]{40}")


class ArchiveRefused(Exception):
    pass


#: What to do when a policy with the same digest (mode and bands) is already archived. "same_participant": the same GitHub login (compared case-insensitively);
#: "other_participant": anyone else. "refuse" publishes no row and tells the author which earlier submission it repeats; "allow" publishes as usual and the repeat is
#: only identified (the `duplicates` of the archive result, logged by `intake_v2`). Change `other_participant` to "refuse" to stop others repeating a published policy.
DUPLICATE_RULES = {"same_participant": "refuse", "other_participant": "allow"}

#: The result axes an entry may record, and the value each one has for the result the engine prices by default. An
#: entry equal to this on every axis is a LEGACY entry and records none of the keys, so it is byte-identical to every
#: row already on `submission-results` (`test_the_coherent_default_is_byte_identical_to_what_the_archive_already_holds`).
KIND_DEFAULT = {"readout": "coherent", "primitive": None, "design": None, "comparator": None, "synthesis": None,
                "fullPrimitive": None, "aqft": None, "leaf": None, "adder": None}
#: The adder styles an entry may record: the legacy price is the absence of the key, the declared bit-sliced adder is
#: `"sliced"` (`export_v2.request.SLICED_ADDER`, the publish request's `archive.adder`).
ADDER_SLICED = "sliced"
ADDERS = (None, ADDER_SLICED)
#: The negation styles an entry may record (the `negation` axis, `KIND_DEFAULT_EXT`): the default price is the absence of
#: the key, the one-qubit scratch negation is `"scratch"`.
NEGATION_SCRATCH = "scratch"
NEGATIONS = (None, NEGATION_SCRATCH)
# freeing:steps begin
#: The catalytic phase-product steps an entry may record (the `steps` axis, `KIND_DEFAULT_EXT`): each catalytic step of Steps 1, 2, 4, 5 with
#: its declared ceiling. The default is no key at all.
STEP_NAMES = ("step1", "step2", "step4", "step5")
# freeing:steps end
# freeing:H3 begin -- the selective kick recorded on the same axis (`export_v2/kick_overlay.py`; Lean `FullRunDesign.jsonWithKicks`)
KICK_BACKEND = "selective_kick"
KICK_BITS_KEY = "max_gradient_bits"
KICK_STEP_NAMES = ("step2", "step4")
KICK_MIN_BITS, KICK_MAX_BITS = 4, 32
# freeing:H3 end
READOUTS = ("coherent", "semiclassical")
#: The synthesis primitives `export_v2.primitive_overlay` prices standalone, and WHICH KIND OF NUMBER each one's T is:
#: catalyticB2 charges every phase site the worst-case full-width carry path, so its T is DETERMINISTIC; adaptiveB3
#: probes repeat-until-success against a pinned atlas, so its T is an UNCONDITIONAL EXPECTATION. The default
#: `rossSelinger` is recorded as the ABSENCE of the key, never as a value, because it stamps nothing into the compiled
#: document and is priced by the engine itself. Pinned against the overlay's own `PRIMITIVE_OF` and the `kind` its
#: `project` returns, so the two cannot drift.
PRIMITIVE_T_SITE_KIND = {"catalyticB2": "deterministic", "adaptiveB3": "expectedAdaptive"}
#: The kind of T of an entry that records BOTH a `catalyticB2` primitive and a synthesis method (freeing:audit-fix B3): the primitive prices a
#: deterministic base (`fullRun.expected.baseT`) and the method's terms add an expectation to it (`expected.terms`), so the entry's T is neither
#: the primitive's `deterministic` nor the method's `expected` alone. It is its own value, never one of the other two, so no entry already
#: archived (each records a primitive or a synthesis, never both) can carry it, and the one durable record never says the pair is either claim.
MIXED_T_KIND = "deterministicPlusExpected"
#: The boards a submission's rows occupy, by the board its policy is priced on: a PhaseProduct policy enters its own
#: standalone board and the full order-finding board, a PhaseTripleProduct policy only its own (AGENTS.md, "A
#: submission"). An index entry written before `board` was recorded falls back to the PhaseProduct pair, which is what
#: the rows already on the branch are.
BOARDS_OF = {"pp": ["pp", "full"], "ptp": ["ptp"]}
#: The board sets an entry may name, sorted. Legacy and first entries name their whole set; a variant names only what
#: it re-prices.
BOARD_SETS = (["full", "pp"], ["full"], ["pp"], ["ptp"])
#: WHERE each axis re-prices. A readout design and a QFT design re-price the full order-finding run -- both are read by
#: `mapping.ranked_price_of` out of the panel's `fullRun` block, and nothing else. A synthesis primitive re-prices the
#: STANDALONE board only: `primitive_overlay` prices `pp` and `ptp` and states that "the full order-finding board takes
#: no primitive", and its hook sits in `pricing.price_views`'s single-product branch. The boards an axis does not
#: re-price carry the same rows under either result, which is exactly why a variant surrenders them to the earlier entry.
AXIS_BOARD = {"readout": "full", "design": "full", "primitive": "standalone", "comparator": "full", "synthesis": "full",
              "fullPrimitive": "both", "aqft": "full", "leaf": "both", "adder": "all"}
#: Axes added after `KIND_DEFAULT`, `AXIS_BOARD` and `AXIS_BOARDS` were fixed: their own tables, so those three (and the
#: `entry_kind` of every entry written before) stay as they were. An entry names such an axis only when it declares it;
#: `entry_kind` returns the key only for an entry that has it. `axis_board` reads both tables.
KIND_DEFAULT_EXT = {"negation": None, "steps": None, "overflow": None}      # freeing:steps, shave
AXIS_BOARD_EXT = {"negation": "all", "steps": "full", "overflow": "all"}
# shave begin
#: The overflow modes an entry may record (the `overflow` axis, `KIND_DEFAULT_EXT`): the default (grow) price is the absence of
#: the key, the ancilla-free PhaseProduct (`def submittedOverflow : Shor.OverflowMode := .shave`) is `"shave"`. It re-prices every
#: board, so a participant may hold a grow row and a shave row of one policy. A shave entry also records `shaveCanonicalDigest`,
#: the sha256 of its point program (`export_v2.shave_law.canonical_digest`): the AF circuit is a function of the points alone,
#: so two shave entries of policies whose `ops` differ but whose points agree are one result (`find_duplicates`).
OVERFLOW_SHAVE = "shave"
OVERFLOWS = (None, OVERFLOW_SHAVE)
SHAVE_DIGEST_KEY = "shaveCanonicalDigest"
# shave end
#: The boards an `AXIS_BOARD` value re-prices: the PhaseProduct leaf, and the full-board primitive (catalyticB2 re-prices
#: the PhaseProduct row at every delta as well as the full run), re-price the standalone row and the full run alike, and
#: `"all"` (the adder style) does too, because a shifted add is priced on both.
AXIS_BOARDS = {"full": ("full",), "standalone": ("standalone",), "both": ("full", "standalone"),
               "all": ("full", "standalone")}
#: The compiled PhaseProduct leaf an entry records (`export_v2.phase_leaf`): shape only here, the values were bound by
#: the intake (`phase_leaf.leaf_of_selection`) and re-derived by the request (`request.archive_leaf_of`).
LEAF_SCHEMA = "forshor.phase-leaf/v1"
#: The signed-product leaf's compiled form label (the archive layer's one constant for its working name; `export_v2/signed_product_leaf.FORM`,
#: `scripts/ci/policy_source.SHELL_LEAF_FORM`). It is a PhaseProduct-board leaf: a PhaseTripleProduct entry cannot carry it.
SHELL_LEAF_FORM = "signed_product"
LEAF_FORMS = ("rotations", "cma", SHELL_LEAF_FORM)       # freeing:SP
#: The boards whose policies may carry a compiled leaf: the PhaseProduct board and the PhaseTripleProduct board.
LEAF_BOARDS = ("pp", "ptp")
#: The boards whose policies may declare the bit-sliced adder, and the axes a PhaseTripleProduct entry that declares a leaf,
#: the sliced adder or the scratch negation may also differ on (those three only: the other axes re-price the full run
#: or are priced on the PhaseProduct board).
ADDER_BOARDS = ("pp", "ptp")
PTP_OPTION_AXES = ("leaf", "adder", "negation", "overflow")      # shave: the ancilla-free PhaseTripleProduct
#: The synthesis methods (`export_v2.fallback_overlay.METHODS`) and the sites a synthesis result is keyed by: its
#: RESOLVED per-site methods (`fallback_overlay.duplicate_key`), so a global method and the same method named at every
#: site are one result, and a selection that resolves to Ross-Selinger everywhere is no result at all.
SYNTHESIS_METHODS = ("ross_selinger", "fallback", "mixed_fallback", "direct")
SYNTHESIS_SITES = {"reference": ("data", "work", "scratch", "step1", "step2", "step4", "step5", "rest"),
                   "hybrid": ("data", "work", "comparator", "step1", "step2", "step4", "step5", "rest")}
#: The one site a coherent route adds (the exponent register's inverse QFT). A coherent-route key names it only when the design does
#: (`export_v2.coherent_synthesis.duplicate_key`), so every key written before is still a key of `SYNTHESIS_SITES` alone; the
#: archive accepts either spelling of a route's sites (freeing:G2).
SYNTHESIS_EXPONENT_SITE = "exponent"
#: The primitive priced on the FULL board (`export_v2.full_board_primitive`, the publish request's
#: `archive.primitive`), a different axis from the standalone `primitive` above: it re-prices the full run and leaves the
#: standalone row alone. Recorded with the kind of number its T is, as the standalone axis is (`fullPrimitiveTKind`).
FULL_PRIMITIVE_T_KIND = {"catalyticB2": "deterministic", "adaptiveB3": "expectedAdaptive"}
#: The approximate-QFT driver that was priced (the publish request's `archive.aqft`, the compiled
#: `forshor.aqft-driver/v1` object; `export_v2.aqft_overlay`, the full board only). Shape only here: the values were bound
#: by the intake (`intake_v2.compiled_aqft`) and re-derived by the request (`request.check_archive_aqft`).
AQFT_SCHEMA = "forshor.aqft-driver/v1"
AQFT_ROLES = ("work", "dataCarry", "scratch")
AQFT_PARAMETER = {"classic": "m", "directCT": "t", "arithmeticCT": "t"}
#: The one non-default comparator and the keys of its selection (`hybrid_census.selection_of` without the block; the
#: site's `hybridSelectionSchema`), with the a = -M routes it may name.
HYBRID_COMPARATOR = "HRS-PP-hybrid"
COMPARATOR_SELECTION_KEYS = ("comparator", "readout", "approx_ct", "scaled_route", "design")
#: The optional key of a selection that declared the flag-carry Step 3, and its one value.
COMPARATOR_STEP3_KEY, COMPARATOR_STEP3_FLAG = "step3", "flag_carry"
#: The optional keys a comparator selection may carry besides `COMPARATOR_SELECTION_KEYS`, each with the predicate its value
#: must satisfy. This registry is the one list the shape check (`_comparator_shape`) and the writer (`write_policy`) read: a
#: key registered here is accepted, stored with the selection and returned by `entry_kind`; a key that is registered
#: nowhere is refused by both. Registration order is the order of the keys inside a stored selection, after the required ones.
COMPARATOR_OPTIONAL_KEYS: Dict[str, Callable[[Any], bool]] = {
    COMPARATOR_STEP3_KEY: lambda value: value == COMPARATOR_STEP3_FLAG,
}
SCALED_ROUTES = ("A", "B-Y", "B-ext", "B-pp")
#: Price fields an index entry must never carry. `T` / `rankedT` because `primitive_overlay` makes deterministic and
#: expected-adaptive T structurally uncollapsible and a bare field would undo it here; `ranked_upper_T` because an
#: interval endpoint is not a bound; `qubits` because the full run's count is the live-qubit PEAK and the static layout
#: total is several times larger (`mapping.peak_label` states the distinction the panel renders, and the full board's
#: number comes from `qubits_peak`), so an unlabelled count is ambiguous in its unit.
BARE_PRICE_KEYS = ("T", "t", "rankedT", "ranked_upper_T", "qubits")
#: Which submission route an entry archives: a width-keyed policy (the default, recorded as NO key, so every row already on
#: the branch is unchanged) or a tree submission (`TreePolicySubmission`, `evaluation/tree_route`), recorded as
#: `"route": "tree"`. A tree's digest is `tree_route.verify.digest_of` (its bands, options and tree), so a tree never
#: collides with a policy; a tree records the same result axes a policy does.
ROUTES = ("policy", "tree")
ROUTE_DEFAULT = "policy"


class DuplicatePolicy(ArchiveRefused):
    """A policy this submission repeats, and a rule that refuses it. `duplicate_of` describes the earlier archived submission.

    `source` names which check refused, because the same message was raised from two of them (census C21): the readout
    variant planner, whose refusal the writer may catch as control flow, and the writer's own duplicate rules. An
    operator reading a refused run could not tell whether the repeat was found while planning the readout variant or
    while writing the entry, and those are different places to look."""

    def __init__(self, duplicate_of: Dict[str, Any], source: str = "the archive's duplicate rules"):
        who = "you" if duplicate_of["sameParticipant"] else "another participant"
        comparison = "an equivalent PhaseTripleProduct program" if source == PTP_REPEAT else "this exact policy"
        super().__init__(f"{who} already submitted {comparison} as pull request #{duplicate_of['pull']} (commit {duplicate_of['policyId'][:7]}, "
                         f"{str(duplicate_of['createdAt'])[:10]}); each policy can be published once"
                         + (" per participant" if duplicate_of["sameParticipant"] and source != PTP_REPEAT else "")
                         + f" (refused by {source})")
        self.duplicate_of = duplicate_of
        self.source = source


def sha256(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def github_source(head_sha: str, token: str, request_json: Callable[..., Any], repository: str = REPOSITORY) -> str:
    """`Policy.lean` as it is at `head_sha` on GitHub (the contents API returns it base64-encoded)."""
    doc = request_json(f"https://api.github.com/repos/{repository}/contents/{SOURCE_PATH}?ref={head_sha}", token)
    if doc.get("encoding") != "base64" or not isinstance(doc.get("content"), str):
        raise ArchiveRefused(f"GitHub returned no file content for {SOURCE_PATH} at {head_sha}")
    return base64.b64decode(doc["content"]).decode()


def github_summary(head_sha: str, token: str, request_json: Callable[..., Any], repository: str = REPOSITORY) -> Optional[str]:
    """`summary.tex` as it is at `head_sha` on GitHub, or None when the commit has no such file (HTTP 404: the only answer that means "no summary"; any other failure
    propagates, so an outage never turns into "no summary"). Strict UTF-8: a file that is not text is refused here, whatever the verification says."""
    try:
        doc = request_json(f"https://api.github.com/repos/{repository}/contents/{SUMMARY_PATH}?ref={head_sha}", token)
    except RuntimeError as error:
        if "HTTP 404" in str(error):
            return None
        raise
    if isinstance(doc, list) or doc.get("type") not in (None, "file") or doc.get("encoding") != "base64" or not isinstance(doc.get("content"), str):
        raise ArchiveRefused(f"{summary_tex.NAME} is not a regular file at {head_sha}")
    data = base64.b64decode(doc["content"])
    why = summary_tex.problem(data)
    if why:
        # summary_tex.problem's three messages are raised here and again from check_summary below, so each
        # route says which file it read. Here it is GitHub's copy at the head commit; there it is the carried copy.
        raise ArchiveRefused(f"{why} (the summary.tex at the pull request's head commit)")
    return data.decode("utf-8")


def read_index(checkout: Path) -> Dict[str, Any]:
    path = checkout / INDEX_PATH
    if not path.exists():
        return {"schema": INDEX_SCHEMA, "policies": []}
    index = json.loads(path.read_text())
    if index.get("schema") != INDEX_SCHEMA or not isinstance(index.get("policies"), list):
        raise ArchiveRefused(f"{INDEX_PATH} is not a {INDEX_SCHEMA} index")
    return index


def policy_ids(checkout: Path) -> List[str]:
    return [p["policy_id"] for p in read_index(checkout)["policies"]]


PTP_REPEAT = "the PhaseTripleProduct program rule"


def _ptp_trace(operations):
    """Group commuting additions by dependency depth, preserving every other operation as a barrier.

    Adding fixed multiples to the same destination commutes if neither source
    changes. A read of an earlier destination or a write to an earlier source
    must stay ordered. Never move a gate across a phase checkpoint or a shift.
    """
    from export_v2.point_rule import op_of

    layers = []
    reads, writes = {}, {}
    for raw in operations:
        op = op_of(raw)
        if op[0] != 'addScaled' or op[1] == op[2]:
            yield from (sorted(layer) for layer in layers)
            yield op
            layers.clear()
            reads.clear()
            writes.clear()
            continue
        dst, src = op[1:3]
        level = max(writes.get(src, 0), reads.get(dst, 0))
        if level == len(layers):
            layers.append([])
        layers[level].append(op)
        reads[src] = max(reads.get(src, 0), level + 1)
        writes[dst] = max(writes.get(dst, 0), level + 1)
    yield from (sorted(layer) for layer in layers)


def _ptp_program(policy):
    from export_v2.canon import sha256_hex

    bands = [{**band, 'operations': list(_ptp_trace(band['operations']))} for band in policy['bands']]
    return sha256_hex(bands)


def _check_ptp_repeat(checkout, index, verification, kind, head, login, published_ids, retired_ids, shave_digest):
    """Compare against the live archive before writing, including on retry of an orphaned archive entry."""
    from export_v2 import canon, point_rule

    if published_ids is not None and head in published_ids:
        return  # the existing published head is handled by the idempotency check
    policy = verification['policy']
    program = None
    for prior in index['policies']:
        prior_id = prior['policy_id']
        if (prior_id == head or prior['board'] != 'ptp' or prior['mode'] != verification['mode']
                or prior_id in (retired_ids or ()) or (published_ids is not None and prior_id not in published_ids)
                or entry_kind(prior) != kind):
            continue
        same = (prior['digest'] == verification['digest'] or
                (shave_digest is not None and prior.get(SHAVE_DIGEST_KEY) == shave_digest))
        if not same and shave_digest is None:
            if not HEAD.fullmatch(prior_id):
                raise ArchiveRefused('invalid PhaseTripleProduct archive id')
            saved = json.loads((checkout / DIR / prior_id / 'policy.json').read_bytes())['policy']
            if canon.policy_digest(saved) != prior['digest']:
                raise ArchiveRefused('PhaseTripleProduct archive does not match its index')
            if program is None:
                program = _ptp_program(policy)
            # Intermediate widths can change when additions commute. A different
            # exact ladder is a distinct implementation even with the same trace.
            same = (_ptp_program(saved) == program and point_rule.exact_ladder(saved, 2048)
                    == point_rule.exact_ladder(policy, 2048))
        if same:
            source = prior['source']
            owner = source.get('github_login') or ''
            raise DuplicatePolicy({'policyId': prior_id, 'login': owner, 'pull': source.get('pr_number'),
                                   'createdAt': source.get('created_at'), 'sameParticipant': owner.lower() == login.lower()},
                                  PTP_REPEAT)


def find_duplicates(index: Dict[str, Any], *, digest: str, mode: str, login: str, head_sha: str,
                    published_ids: Optional[Collection[str]] = None, shave_digest: Optional[str] = None) -> List[Dict[str, Any]]:
    """The archived submissions with this policy (same digest and mode), other than `head_sha` itself, oldest first. The archive is written before the publisher is
    called, so an entry can exist for a head that was never published; when `published_ids` (the publisher's own list of published heads) is given, only those count.
    `shave_digest` (an ancilla-free result's point program, `SHAVE_DIGEST_KEY`): an ancilla-free entry with the same point program counts as
    the same policy too, whatever its digest (C §4.1)."""
    found = []
    for p in index["policies"]:
        same = p["digest"] == digest or (shave_digest is not None and p.get(SHAVE_DIGEST_KEY) == shave_digest)     # shave
        if not same or p["mode"] != mode or p["policy_id"] == head_sha:
            continue
        if published_ids is not None and p["policy_id"] not in published_ids:
            continue
        who = str(p["source"].get("github_login") or "")
        found.append({"policyId": p["policy_id"], "login": who, "pull": p["source"].get("pr_number"), "createdAt": p["source"].get("created_at"),
                      "sameParticipant": who.lower() == login.lower()})
    return sorted(found, key=lambda d: (d["createdAt"] or "", d["policyId"]))


def _design_shape(design: Optional[Dict[str, Any]]) -> bool:
    """Shape only: a non-empty mapping of QFT family -> that family's own choice. The VALUES are not re-checked here --
    `full_run_design` delegates them to `qft_overlay.parse_design`, so there is one validator in the repo and not two,
    and what the archive records is what that validator already accepted."""
    return design is None or (isinstance(design, dict) and bool(design)
                              and all(isinstance(k, str) and isinstance(v, dict) for k, v in design.items()))


def _comparator_shape(selection: Optional[Dict[str, Any]], readout: Optional[str] = None) -> bool:
    """Shape only, as `_design_shape`: None (the scratch comparator) or the hybrid's selection with exactly its keys, whose
    readout is the entry's own readout axis. The VALUES were bound by `comparator_overlay.bind_compiled_hybrid`. The keys are the
    required ones plus those of `COMPARATOR_OPTIONAL_KEYS` that the selection carries, each holding a value its predicate accepts."""
    if selection is None:
        return True
    optional = tuple(key for key in COMPARATOR_OPTIONAL_KEYS if isinstance(selection, dict) and key in selection)
    keys = COMPARATOR_SELECTION_KEYS + optional
    return (isinstance(selection, dict) and tuple(sorted(selection)) == tuple(sorted(keys))
            and all(COMPARATOR_OPTIONAL_KEYS[key](selection[key]) for key in optional)
            and selection["comparator"] == HYBRID_COMPARATOR and selection["readout"] in READOUTS
            and (readout is None or selection["readout"] == readout)
            and selection["scaled_route"] in SCALED_ROUTES
            and (selection["approx_ct"] is None or (isinstance(selection["approx_ct"], dict) and bool(selection["approx_ct"])))
            and _design_shape(selection["design"]))


def _aqft_shape(driver: Optional[Dict[str, Any]]) -> bool:
    """None (no driver) or a compiled driver object naming at least one approximated role, each a choice and its positive
    parameter."""
    if driver is None:
        return True
    if not (isinstance(driver, dict) and driver.get("schema") == AQFT_SCHEMA and set(driver) - {"schema"}
            and set(driver) - {"schema"} <= set(AQFT_ROLES)):
        return False
    for role in set(driver) - {"schema"}:
        c = driver[role]
        p = AQFT_PARAMETER.get(c.get("choice")) if isinstance(c, dict) else None
        if p is None or set(c) != {"choice", p} or type(c[p]) is not int or c[p] < 1:
            return False
    return True


def _kind_text(kind: Dict[str, Any]) -> str:
    """A result kind as the refusals have always printed it: the comparator, synthesis, full-board primitive, aqft, leaf, adder and negation
    axes are named only when they are not the default, so a refusal on every other entry reads exactly as before."""
    return str({k: v for k, v in kind.items() if k not in ("comparator", "synthesis", "fullPrimitive", "aqft", "leaf",
                                                       "adder", "negation", "steps", "overflow")
                or v is not None})


def _leaf_class(leaf: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """The declaration a leaf axis value names, with its cma ceiling in lowest terms (ForShor's `ErrorCeiling.canon`,
    `export_v2.phase_leaf.canonical_ceiling`): `250e-6` and `25e-5` are one declaration, also in an entry that recorded
    the ceiling as printed. The publisher keys a participant's entries for one policy by this declaration."""
    if not isinstance(leaf, dict) or not isinstance(leaf.get("max_error"), str):
        return leaf
    m = re.fullmatch(r"([0-9]+)e-([0-9]+)", leaf["max_error"])
    if m is None:
        return leaf
    units, scale = int(m.group(1)), int(m.group(2))
    while scale > 0 and units != 0 and units % 10 == 0:
        units, scale = units // 10, scale - 1
    return {**leaf, "max_error": f"{units}e-{scale}"}


def _leaf_shape(leaf: Optional[Dict[str, Any]]) -> bool:
    """None (no leaf) or a compiled leaf object of a printed form (its values were bound by `phase_leaf`)."""
    return leaf is None or (isinstance(leaf, dict) and leaf.get("schema") == LEAF_SCHEMA and leaf.get("form") in LEAF_FORMS)


def _synthesis_shape(synthesis: Optional[Dict[str, Any]]) -> bool:
    """Shape only: None (every site Ross-Selinger) or one route's sites each mapped to a method, not all Ross-Selinger."""
    return synthesis is None or (isinstance(synthesis, dict)
                                 and any(set(synthesis) in (set(v), set(v) | {SYNTHESIS_EXPONENT_SITE}) for v in SYNTHESIS_SITES.values())
                                 and all(m in SYNTHESIS_METHODS for m in synthesis.values())
                                 and any(m != "ross_selinger" for m in synthesis.values()))


def _steps_shape(steps: Optional[Dict[str, Any]]) -> bool:       # freeing:steps
    """Shape only: None or a non-empty mapping of some of `STEP_NAMES` to `{"backend": "catalytic", "max_error": <ceiling text>}`."""
    return steps is None or (isinstance(steps, dict) and bool(steps) and set(steps) <= set(STEP_NAMES)
                             and all(isinstance(v, dict) and (
                                 (set(v) == {"backend", "max_error"} and v["backend"] == "catalytic"
                                  and isinstance(v["max_error"], str) and bool(v["max_error"]))
                                 # freeing:H3 begin -- a selective kick: Step 2 or Step 4, 4 to 32 gradient bits, beside no catalytic step
                                 or (set(v) == {"backend", KICK_BITS_KEY} and v["backend"] == KICK_BACKEND and k in KICK_STEP_NAMES
                                     and type(v[KICK_BITS_KEY]) is int and KICK_MIN_BITS <= v[KICK_BITS_KEY] <= KICK_MAX_BITS))
                                 # freeing:H3 end
                                     for k, v in steps.items())
                             and (all(v["backend"] == KICK_BACKEND for v in steps.values())      # freeing:H3 (a kick row carries kicks alone)
                                  or all(v["backend"] == "catalytic" for v in steps.values())))


# freeing:steps begin
#: The delta every full-run option is priced at (`export_v2.mapping.DESIGN_DELTA`): the full-board panels of the other deltas carry the design-free
#: substitute price, so the options are read off this one panel.
DESIGN_DELTA = "1e-2"


def _full_run_blocks(request: Dict[str, Any]) -> List[Dict[str, Any]]:
    """The `fullRun` block of the full-board panel at `DESIGN_DELTA` of a publish request (`export_v2.request`'s dict, the publisher's input)."""
    return [(p.get("panel") or {}).get("fullRun") or {} for p in request.get("priced", []) if p.get("board") == "full" and p.get("delta") == DESIGN_DELTA]


def _one_of(values: List[Any], what: str) -> Any:
    """The one value every panel of a request states (a request prices one result on all its panels), or a refusal."""
    first = values[0] if values else None
    if any(v != first for v in values):
        raise ArchiveRefused(f"the panels of one request disagree on {what}")
    return first


def steps_of_request(request: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """The `steps` axis of a publish request, read off its full-board panels: the catalytic phase-product steps of a COMPOSED price --
    a hybrid's (`fullRun.hybrid.phaseSteps`), a driver's (`fullRun.aqft.design.phaseSteps`), or the measured reference run's beside
    catalyticB2 or an expected price (`fullRun.readoutQft.phaseSteps` with `fullRun.primitive` / `fullRun.expected`) -- or None. The
    measured reference run's own steps without either (the price that existed before the composer) record nothing, as they never did."""
    found = []
    for run in _full_run_blocks(request):
        block = ((run.get("hybrid") or {}).get("phaseSteps") or ((run.get("aqft") or {}).get("design") or {}).get("phaseSteps")
                 or ((run.get("readoutQft") or {}).get("phaseSteps") if (run.get("primitive") or run.get("expected")) else None))
        steps = {name: {"backend": x["backend"], "max_error": x["maxError"]} for name, x in ((block or {}).get("steps") or {}).items()
                 if x.get("backend") == "catalytic" and x.get("maxError")}
        # freeing:H3 begin -- the selective kicks of a kick price (`fullRun.kick.steps`), recorded as the Lean serializer prints them
        steps.update({name: {"backend": KICK_BACKEND, KICK_BITS_KEY: x["maxGradientBits"]}
                      for name, x in ((run.get("kick") or {}).get("steps") or {}).items() if isinstance(x.get("maxGradientBits"), int)})
        # freeing:H3 end
        found.append({n: steps[n] for n in STEP_NAMES if n in steps} or None)
    return _one_of(found, "its catalytic steps")


def synthesis_of_request(request: Dict[str, Any]) -> Optional[Dict[str, str]]:
    """The `synthesis` axis (`fallback_overlay.duplicate_key`): the RESOLVED method of every site the route offers, from the full panel's
    declared fields (`fullRun.synthesis.design`: a global method and per-site overrides), or None for Ross-Selinger everywhere."""
    found = []
    for run in _full_run_blocks(request):
        design = (run.get("synthesis") or {}).get("design")
        if design is None:
            found.append(None)
            continue
        route = "hybrid" if run.get("hybrid") else "reference"
        sites = SYNTHESIS_SITES[route] + ((SYNTHESIS_EXPONENT_SITE,) if SYNTHESIS_EXPONENT_SITE in (design.get("sites") or {}) else ())
        glob = design.get("global") or "ross_selinger"
        resolved = {site: (design.get("sites") or {}).get(site, glob) for site in sites}
        found.append(None if all(m == "ross_selinger" for m in resolved.values()) else dict(sorted(resolved.items())))
    return _one_of(found, "its synthesis methods")


def design_of_request(request: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """The QFT `design` axis (`full_run_design.design_of`: the touched families, and the catalytic steps joined flat beside them) of a request that
    prices a design on the reference run: off the families of the measured, coherent or driver block at `DESIGN_DELTA`. A hybrid's design is the
    comparator selection's (`archive.comparator.design`), so it returns None there."""
    found = []
    for run in _full_run_blocks(request):
        block = None if run.get("hybrid") else (run.get("readoutQft") or run.get("qft") or (run.get("aqft") or {}).get("design"))
        design: Dict[str, Any] = {}
        for family, x in ((block or {}).get("families") or {}).items():
            if x.get("backend") == "catalytic" or x.get("target") == "approximate":
                design[family] = {"backend": x["backend"], "target": x["target"], **({"max_error": x["maxError"]} if x.get("maxError") else {})}
        for step, x in (((block or {}).get("phaseSteps") or {}).get("steps") or {}).items():
            if x.get("backend") == "catalytic" and x.get("maxError"):
                design[step] = {"backend": "catalytic", "max_error": x["maxError"]}
        found.append(dict(sorted(design.items())) or None)
    return _one_of(found, "its QFT design")


def leaf_of_request(request: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """The `leaf` axis: the declaration a leaf price names (the compiled `forshor.phase-leaf/v1` object), from the first panel that has one."""
    for p in request.get("priced", []):
        panel = p.get("panel") or {}
        block = (panel.get("fullRun") or {}).get("leaf") if p.get("board") == "full" else panel.get("leaf")
        if block:
            params = block.get("params") or {}
            if block["form"] == "rotations":
                return {"schema": LEAF_SCHEMA, "form": "rotations", "method": block["method"]}
            if block["form"] == SHELL_LEAF_FORM:        # freeing:SP
                return {"schema": LEAF_SCHEMA, "form": SHELL_LEAF_FORM}
            return {"schema": LEAF_SCHEMA, "form": "cma", "max_error": params["maxError"],
                    **({"max_leaf_bits": params["maxLeafBits"]} if params.get("maxLeafBits") is not None else {}),
                    **({"rest": params["rest"]} if params.get("rest") is not None else {})}
    return None


def axes_of_request(request: Dict[str, Any]) -> Dict[str, Any]:
    """The `write_policy` / `plan_readout_variant` keywords a publish request determines, so an archive entry can be written from the very request
    the publisher is sent: `readout`, `comparator`, `full_primitive`, `aqft`, `adder`, `negation`, `steps`, `synthesis`, `leaf` and `design` (a key is
    present only when the request sets it). `design` and `synthesis` are read back off the priced panels as `full_run_design.design_of` and
    `fallback_overlay.duplicate_key` produce them from the declaration; the intake passes the declaration's own, which these are checked against."""
    archive = request.get("archive") or {}
    out: Dict[str, Any] = {"readout": "semiclassical" if (request.get("submission") or {}).get("verification", {}).get("readout") else "coherent"}
    if archive.get("comparator") is not None:
        out["comparator"] = archive["comparator"]
    if archive.get("primitive") is not None:
        out["full_primitive"] = {"catalytic-b2": "catalyticB2", "adaptive-b3": "adaptiveB3"}[archive["primitive"]["backend"]]
    for key, name in (("aqft", "aqft"), ("adder", "adder"), ("negation", "negation"), ("overflow", "overflow"),
                      (SHAVE_DIGEST_KEY, "shave_digest")):
        if archive.get(key) is not None:
            out[name] = archive[key]
    for name, value in (("steps", steps_of_request(request)), ("synthesis", synthesis_of_request(request)), ("leaf", leaf_of_request(request)),
                        ("design", design_of_request(request))):
        if value is not None:
            out[name] = value
    return out
# freeing:steps end


def entry_kind(entry: Dict[str, Any]) -> Dict[str, Any]:
    """Which result an archived entry records, on every axis the archive admits (`KIND_DEFAULT`). A legacy entry names
    none of them and means the coherent readout, the default `rossSelinger` primitive and no QFT design -- which is what
    every row already on the branch is -- so reading one never needs a backfill. An axis of `KIND_DEFAULT_EXT` is part of the
    result only for an entry that records it, so the dict of every other entry is the one above and nothing more."""
    kind = {axis: entry.get(axis, default) for axis, default in KIND_DEFAULT.items()}
    kind.update({axis: entry[axis] for axis in KIND_DEFAULT_EXT if axis in entry})
    return kind


def axis_board(axis: str) -> str:
    """The `AXIS_BOARD` value of a result axis, from `AXIS_BOARD` or, for an axis added later, `AXIS_BOARD_EXT`."""
    return AXIS_BOARD[axis] if axis in AXIS_BOARD else AXIS_BOARD_EXT[axis]


def entry_boards(entry: Dict[str, Any]) -> List[str]:
    """The boards an archived entry's rows occupy. Legacy entries name none and mean every board their own board's
    policy enters."""
    return entry.get("boards") or BOARDS_OF.get(entry.get("board"), ["pp", "full"])


def variant_boards(board: str, asked: Dict[str, Any], other: Dict[str, Any]) -> List[str]:
    """The boards of a `board` policy whose rows DIFFER between result kinds `asked` and `other`, in board order.

    Read off `AXIS_BOARD` (and `AXIS_BOARD_EXT`) rather than hard-coded, so each axis surrenders the right half: a readout or a QFT design
    re-prices the full run and leaves the standalone row alone (the readout variant rule), while a synthesis primitive re-prices
    the standalone row and leaves the full run alone -- the same rule with the two boards exchanged, because the full
    order-finding board takes no primitive. The boards NOT in this list carry the same rows under both kinds, so the
    earlier entry keeps them and the later one is a variant of it."""
    where = {b for axis in (*KIND_DEFAULT, *KIND_DEFAULT_EXT) if asked.get(axis) != other.get(axis)
             for b in AXIS_BOARDS[axis_board(axis)]}
    return [b for b in BOARDS_OF.get(board, ["pp", "full"]) if ("full" if b == "full" else "standalone") in where]


def entry_route(entry: Dict[str, Any]) -> str:
    """The route an archived entry records; a legacy entry names none and is a policy."""
    return entry.get("route", ROUTE_DEFAULT)


def check_entry(entry: Dict[str, Any]) -> Dict[str, Any]:
    """Refuse an index entry that flattens what it archives. Two ways it could:

    a bare price field, which would let a reader rank a number without its kind -- `primitive_overlay` refuses the
    same thing at the other end of the pipeline, and the archive is the copy that is kept forever; or a primitive recorded with a T kind that is not the one the overlay prices it
    with, which would say `adaptiveB3`'s expectation is a deterministic cost (or the reverse) in the one durable record
    of it."""
    bare = [k for k in BARE_PRICE_KEYS if k in entry]
    if bare:
        raise ArchiveRefused(f"an archive entry records which result was archived, never the number: remove {bare} "
                             "and record a field whose name says what kind of number it is")
    full = entry.get("fullPrimitive")
    if full is not None and entry.get("fullPrimitiveTKind") != FULL_PRIMITIVE_T_KIND.get(full):
        raise ArchiveRefused(f"the full-board {full} prices a {FULL_PRIMITIVE_T_KIND.get(full)!r} T, not a "
                             f"{entry.get('fullPrimitiveTKind')!r} one; a deterministic and an expected T are never the same claim")
    if "route" in entry and entry["route"] not in ROUTES[1:]:
        raise ArchiveRefused(f"unknown route {entry['route']!r}: an entry records `route` only for {list(ROUTES[1:])}, "
                             f"and a {ROUTE_DEFAULT} as no key at all")
    primitive = entry.get("primitive")
    synthesis = entry.get("synthesis")
    if primitive is not None and synthesis is not None:
        # catalyticB2's deterministic base plus the method's expectation is its own kind; adaptiveB3's expected base plus the
        # method's expectation is an expectation.
        want = MIXED_T_KIND if primitive == "catalyticB2" else "expected" if primitive == "adaptiveB3" else None
        if want is None or entry.get("tKind") != want:
            raise ArchiveRefused(f"a synthesis result beside {primitive} is a {want!r} T: beside catalyticB2 a {MIXED_T_KIND!r} one "
                                 "(its deterministic base plus the method's expectation), beside adaptiveB3 an 'expected' one")
    elif primitive is not None and entry.get("tKind") != PRIMITIVE_T_SITE_KIND.get(primitive):
        raise ArchiveRefused(f"{primitive} prices a {PRIMITIVE_T_SITE_KIND.get(primitive)!r} T, not a "
                             f"{entry.get('tKind')!r} one; a deterministic and an expected T are never the same claim")
    elif synthesis is not None and entry.get("tKind") != "expected":
        raise ArchiveRefused("a synthesis result is an expected T: it records tKind 'expected' and no primitive")
    if primitive is None and entry.get("tKind") == MIXED_T_KIND:
        raise ArchiveRefused(f"tKind {MIXED_T_KIND!r} belongs to an entry that records both a primitive and a synthesis method")
    if "adder" in entry and entry["adder"] != ADDER_SLICED:
        raise ArchiveRefused(f"unknown adder style {entry['adder']!r}: an entry records `adder` only as {ADDER_SLICED!r}, "
                             "and the legacy price as no key at all")
    if "negation" in entry and entry["negation"] != NEGATION_SCRATCH:
        raise ArchiveRefused(f"unknown negation style {entry['negation']!r}: an entry records `negation` only as {NEGATION_SCRATCH!r}, "
                             "and the default as no key at all")
    # shave begin
    if "overflow" in entry and entry["overflow"] != OVERFLOW_SHAVE:
        raise ArchiveRefused(f"unknown overflow mode {entry['overflow']!r}: an entry records `overflow` only as {OVERFLOW_SHAVE!r}, "
                             "and the default (grow) as no key at all")
    if ("overflow" in entry) != (SHAVE_DIGEST_KEY in entry) or (
            SHAVE_DIGEST_KEY in entry and not re.fullmatch(r"[0-9a-f]{64}", str(entry[SHAVE_DIGEST_KEY]))):
        raise ArchiveRefused(f"an ancilla-free entry records its point program's sha256 ({SHAVE_DIGEST_KEY}), and no other entry does")
    if "overflow" in entry and ("adder" in entry or "negation" in entry):
        raise ArchiveRefused("an ancilla-free entry canonicalises the adder style and the negation to the default, so it records neither")
    # shave end
    if "steps" in entry and not _steps_shape(entry["steps"]):       # freeing:steps
        raise ArchiveRefused(f"unknown catalytic steps {entry['steps']!r}: an entry records `steps` only as the catalytic steps that were priced "
                             f"({list(STEP_NAMES)} with their ceilings), and the plain run as no key at all")
    return entry


def plan_readout_variant(index: Dict[str, Any], *, digest: str, login: str, head_sha: str,
                         readout: str, published_ids: Optional[Collection[str]] = None,
                         mode: str = "PhaseProduct", primitive: Optional[str] = None,
                         design: Optional[Dict[str, Any]] = None, board: str = "pp",
                         comparator: Optional[Dict[str, Any]] = None,
                         synthesis: Optional[Dict[str, Any]] = None,
                         full_primitive: Optional[str] = None,
                         aqft: Optional[Dict[str, Any]] = None,
                         leaf: Optional[Dict[str, Any]] = None,
                         adder: Optional[str] = None,
                         negation: Optional[str] = None,
                         steps: Optional[Dict[str, Any]] = None,      # freeing:steps
                         designs_only: bool = False, overflow: Optional[str] = None,
                         shave_digest: Optional[str] = None) -> Optional[str]:
    """How this participant's own earlier archived copies of this policy bear on it. Return a prior primitive ID, if any.

    `designs_only`: the result names a PhaseProduct-board entry (`phaseProductEntry`), and only this participant's
    order-finding design rows of the policy count; their plain rows (no design) are that entry's own order-finding row,
    not a design, so they hold no readout slot and the owner of an entry may add a coherent design on it.

    Raises `DuplicatePolicy` for a repeat with the same readout. `mode` is the
    board mode to compare on; readout designs exist for PhaseProduct only, but
    `write_policy` asks about every mode it archives, so the same refusal holds.

    Take only visible records into account. Legacy records omit both circuit
    and board metadata and mean coherent readout with a primitive result.
    Future opt-in entries can carry `readout` and `boards` without backfill.

    THAT OPT-IN HAS ARRIVED:
    `intake_v2.publish_verification` now passes the readout, the primitive and
    the design at the archive call site, so a published measured submission
    reaches this planner as the variant it is instead of as the default it is
    not. Nothing is backfilled: a legacy row is still read exactly as written.

    The name and the readout rule are unchanged. The planner now compares on the whole result kind
    (`KIND_DEFAULT`): a repeat is the same policy priced the SAME way on every axis, and differing on any axis -- the
    readout, the synthesis primitive or the QFT design -- is a variant of the earlier entry, which keeps the boards both
    results price alike. `board` is the submission's own board, which decides how many boards there are to divide.

    TWO SENSES OF "PRIMITIVE" MEET HERE and they are different things: the earlier entry a variant derives from,
    which is what this function RETURNS; and the synthesis primitive, which is now one of the axes it compares on
    and is the `primitive` PARAMETER. The return value is the former.

    `leaf` and `adder` are accepted for a PhaseProduct policy and for a PhaseTripleProduct one (`LEAF_BOARDS`, `ADDER_BOARDS`); on a
    PhaseTripleProduct policy they, and `negation`, are the only axes an entry may differ on (`PTP_OPTION_AXES`). A participant's plain
    entry and its leaf, sliced-adder or scratch-negation entries of one policy are separate results, as they are on the PhaseProduct
    board, and a repeat of one declaration is a repeat. `negation` (None or `"scratch"`) is the scratch-negation axis (`KIND_DEFAULT_EXT`):
    like the adder style it prices every board, so only rows of one negation style are planned among each other.
    On a PhaseProduct policy the sliced adder composes with every axis except a synthesis method."""
    asked = {"readout": readout, "primitive": primitive, "design": design, "comparator": comparator, "synthesis": synthesis,
             "fullPrimitive": full_primitive, "aqft": aqft, "leaf": leaf, "adder": adder}
    if negation is not None:
        asked["negation"] = negation
    if steps is not None:       # freeing:steps
        asked["steps"] = steps
    # shave begin
    if overflow is not None:
        asked["overflow"] = overflow
    if overflow not in OVERFLOWS:
        raise ArchiveRefused(f"unknown overflow mode {overflow!r}: the archive admits {OVERFLOW_SHAVE!r} and records the default as no key at all")
    if overflow is not None and board not in ("pp", "ptp"):
        raise ArchiveRefused("R:shave-tree: an ancilla-free result is a band policy's (PhaseProduct or PhaseTripleProduct); it "
                             f"cannot be archived for the {board!r} board")
    if (overflow is None) != (shave_digest is None):
        raise ArchiveRefused(f"an ancilla-free result names its point program's sha256 ({SHAVE_DIGEST_KEY}), and no other result does")
    if overflow is not None and (adder is not None or negation is not None):
        raise ArchiveRefused("an ancilla-free result canonicalises the adder style and the negation to the default; archive it without them")
    # shave end
    if not _steps_shape(steps) or (steps is not None and board != "pp"):
        raise ArchiveRefused(f"unknown catalytic steps: expected the catalytic steps that were priced on a PhaseProduct policy, not {steps!r}")
    if not _leaf_shape(leaf):
        raise ArchiveRefused(f"unknown PhaseProduct leaf: expected the {LEAF_SCHEMA} object that was priced, not {leaf!r}")
    if leaf is not None and board not in LEAF_BOARDS:
        raise ArchiveRefused(f"R:leaf-ptp: a PhaseProduct leaf cannot be archived for the {board!r} board")
    if leaf is not None and leaf.get("form") == SHELL_LEAF_FORM and board != "pp":      # freeing:SP
        raise ArchiveRefused(f"R:signed-product-ptp: the signed-product leaf cannot be archived for the {board!r} board")
    if adder not in ADDERS:
        raise ArchiveRefused(f"unknown adder style {adder!r}: the archive admits {ADDER_SLICED!r} and records the legacy price as no key at all")
    if negation not in NEGATIONS:
        raise ArchiveRefused(f"unknown negation style {negation!r}: the archive admits {NEGATION_SCRATCH!r} and records the default as no key at all")
    if adder is not None and board not in ADDER_BOARDS:
        raise ArchiveRefused("a sliced-adder result is a PhaseProduct entry with no primitive, comparator, synthesis method or aqft driver "
                             "(refused by R:sliced-*); it cannot be archived beside one")
    if adder is not None and board == "pp" and synthesis is not None:
        # The sliced price composes with every other PhaseProduct axis; a synthesis method is priced by its own overlay
        # (`R:sliced-*`), so the pair is not archived.
        raise ArchiveRefused("a sliced-adder result is a PhaseProduct entry with no synthesis method "
                             "(refused by R:sliced-*); it cannot be archived beside one")
    ptp_axes = PTP_OPTION_AXES
    if board == "ptp" and overflow == OVERFLOW_SHAVE and primitive == "catalyticB2" and leaf is None:
        ptp_axes = (*ptp_axes, "primitive")
    if board == "ptp" and any(asked.get(axis) is not None for axis in PTP_OPTION_AXES) \
            and any(asked[axis] != KIND_DEFAULT[axis] for axis in KIND_DEFAULT if axis not in ptp_axes):
        # A PhaseTripleProduct leaf, sliced adder or scratch negation re-prices that board's own rows; the readout design, QFT
        # design, comparator, synthesis method, primitives and aqft driver are the PhaseProduct board's and the full run's.
        raise ArchiveRefused(f"a {board!r} entry that declares a leaf, a sliced adder or a scratch negation carries no readout design, primitive, "
                             "QFT design, comparator, synthesis method, full-board primitive or aqft driver")
    if full_primitive is not None and full_primitive not in FULL_PRIMITIVE_T_KIND:
        raise ArchiveRefused(f"unknown full-board primitive {full_primitive!r}: expected one of {sorted(FULL_PRIMITIVE_T_KIND)}")
    if not _aqft_shape(aqft):
        raise ArchiveRefused(f"unknown aqft driver: expected the {AQFT_SCHEMA} object that was priced, not {aqft!r}")
    if readout not in READOUTS:
        raise ArchiveRefused("unknown readout design")
    if primitive is not None and primitive not in PRIMITIVE_T_SITE_KIND:
        raise ArchiveRefused(f"unknown synthesis primitive {primitive!r}: the archive admits "
                             f"{sorted(PRIMITIVE_T_SITE_KIND)} and records the default rossSelinger as no key at all")
    if not _design_shape(design):
        raise ArchiveRefused("unknown QFT design: expected the per-family mapping that was priced")
    if not _comparator_shape(comparator, readout):
        raise ArchiveRefused(f"unknown comparator selection: expected the {HYBRID_COMPARATOR} selection that was priced "
                             f"({list(COMPARATOR_SELECTION_KEYS)}), with this entry's readout")
    if not _synthesis_shape(synthesis):
        raise ArchiveRefused("unknown synthesis design: expected the resolved per-site methods that were priced")
    if asked != KIND_DEFAULT and board not in BOARDS_OF:
        raise ArchiveRefused(f"a readout, primitive or design result cannot be archived for the {board!r} board")
    if asked != KIND_DEFAULT and not variant_boards(board, asked, KIND_DEFAULT):
        # A readout design and a QFT design re-price the full order-finding run, which a PhaseTripleProduct policy does
        # not enter: `readout_overlay` and `qft_overlay` are PhaseProduct's, and intake refuses the pair from the other
        # end ("readout qualification only supports PhaseProduct"). Refused here whether or not an earlier entry exists,
        # so no such row is ever written -- claiming no board, or claiming its own.
        raise ArchiveRefused(f"this result re-prices no board of a {board!r} policy")
    records = {p["policy_id"]: p for p in index["policies"]}
    primitive_of = None
    for previous in find_duplicates(index, digest=digest, mode=mode, login=login, head_sha=head_sha,
                                    published_ids=published_ids, shave_digest=shave_digest):
        if not previous["sameParticipant"]:
            continue
        entry = records[previous["policyId"]]
        chosen = entry_kind(entry)
        boards = entry_boards(entry)
        if chosen["readout"] not in READOUTS or (chosen["primitive"] is not None and chosen["primitive"] not in PRIMITIVE_T_SITE_KIND) \
                or not _design_shape(chosen["design"]) or not _comparator_shape(chosen["comparator"], chosen["readout"]) \
                or not _synthesis_shape(chosen["synthesis"]) \
                or (chosen["fullPrimitive"] is not None and chosen["fullPrimitive"] not in FULL_PRIMITIVE_T_KIND) \
                or not _aqft_shape(chosen["aqft"]) or not _leaf_shape(chosen["leaf"]) or chosen["adder"] not in ADDERS \
                or chosen.get("negation") not in NEGATIONS or not _steps_shape(chosen.get("steps")) or sorted(boards) not in BOARD_SETS \
                or chosen.get("overflow") not in OVERFLOWS:
            raise ArchiveRefused("unrecognized circuit or boards in published archive entry")
        if chosen["adder"] != asked["adder"] or chosen.get("negation") != asked.get("negation") \
                or chosen.get("overflow") != asked.get("overflow"):          # shave: the overflow mode prices every board too
            # A legacy row and a sliced row of one policy are two prices of it, both of them allowed to a participant: the
            # second is not a repeat, and the two share no board (a shifted add is priced on every board), so each style is
            # planned among its own rows only. The publisher's one-full-board-design-per-readout rule is read per adder style.
            # The negation style is read the same way: it prices every board, so a scratch-negation row and a default one
            # are two prices of the policy.
            continue
        # The publisher keys a participant's entries for one policy by their declared leaf as well: a leaf version of
        # the same tables (or another leaf) is its own row on both boards, never a repeat or a variant of this entry, and
        # every rule below holds within one declaration.
        if _leaf_class(chosen["leaf"]) != _leaf_class(asked["leaf"]):
            continue
        if designs_only and not order_finding_axes(chosen):
            continue
        chosen = {**chosen, "leaf": asked["leaf"]}
        if chosen == asked:
            raise DuplicatePolicy(previous, "the readout variant planner")
        # The publisher keeps ONE design per readout per participant per policy on the full board (its
        # `publishV2` refuses with "This participant already has the <readout> design for this policy"), whatever else differs --
        # a QFT design, a synthesis resolution, a comparator, a full-board primitive or an AQFT driver. A variant that
        # claims the full board next to an earlier same-readout entry that holds it would be archived here and then
        # refused there as an opaque HTTP 400 (PRs 195 and 213), so it is a repeat. A variant that claims only the
        # standalone board (a synthesis primitive) never reaches that check and stays allowed.
        if chosen["readout"] == asked["readout"] and "full" in boards and "full" in variant_boards(board, asked, chosen):
            raise DuplicatePolicy(previous, "the full-board readout rule")
        # It also keeps ONE PhaseProduct row per participant per policy and declaration ("A full-only variant must reuse
        # this participant's published primitive"): a result of the other readout that re-prices the PhaseProduct row
        # too (a full-board primitive, or a synthesis primitive beside another readout) next to an earlier entry that
        # holds both boards would be archived here and refused there, so it is refused here, nothing archived.
        if {"pp", "full"} <= set(boards) and {"pp", "full"} <= set(variant_boards(board, asked, chosen)):
            raise DuplicatePolicy(previous, "the PhaseProduct-row rule")
        kept = [b for b in BOARDS_OF.get(board, ["pp", "full"]) if b not in variant_boards(board, asked, chosen)]
        if any(b in boards for b in kept) and primitive_of is None:
            primitive_of = previous["policyId"]
    return primitive_of


#: The index key of an order-finding entry that names the PhaseProduct-board entry it was built on (its source's
#: `def phaseProductEntry : String := "<id>"`, `scripts/ci/policy_source.py`). Absent on every other entry, so no row
#: already on the branch moves.
PP_ENTRY_KEY = "phaseProductEntry"
#: Proof records of a tree's verification that a reuse must carry unchanged from the PhaseProduct entry, by the stage
#: name the verifier records in `ppEntry.reused` (`evaluation/tree_route/verify.py`).
REUSED_TREE_PROOFS = {"qubits": "qubitsProof", "widths": "widthsProof", "full-qubits": "fullQubitsProof"}


class PPInputRefused(ArchiveRefused):
    """An order-finding submission and the PhaseProduct-board entry it must take as its input (`R:pp-input-*`)."""


def order_finding_axes(kind: Dict[str, Any]) -> List[str]:
    """The axes on which `kind` is an order-finding design: non-default and re-pricing the full order-finding board
    alone (`AXIS_BOARD`). A result with any of them is an order-finding submission, which takes a PhaseProduct-board
    entry as its input; one with none (the coherent default, a leaf, the full-board primitive, the sliced adder) is a
    PhaseProduct submission and enters the PhaseProduct board and its own plain full row together."""
    return [axis for axis in KIND_DEFAULT if AXIS_BOARD[axis] == "full" and kind.get(axis, KIND_DEFAULT[axis]) != KIND_DEFAULT[axis]]


def pp_row_differences(chosen: Dict[str, Any], kind: Dict[str, Any]) -> List[str]:
    """The axes that re-price the PhaseProduct row (the adder, the leaf class, the full-board primitive and the
    standalone primitive, and the overflow mode) on which `kind` differs from an entry's kind `chosen`; only the axes `kind`
    names are compared. `overflow` is an axis of `KIND_DEFAULT_EXT` (absent on every entry written before it) and is compared
    explicitly, so an ancilla-free order-finding design names an ancilla-free PhaseProduct entry and a grow design a grow one."""
    out = [axis for axis in KIND_DEFAULT if AXIS_BOARD[axis] != "full" and axis in kind
           and (_leaf_class(chosen[axis]) != _leaf_class(kind[axis]) if axis == "leaf" else chosen[axis] != kind[axis])]
    if "overflow" in kind and chosen.get("overflow") != kind["overflow"]:        # shave
        out.append("overflow")
    return out


def check_pp_input(index: Dict[str, Any], pp_entry: str, *, digest: str, mode: str, route: str, kind: Dict[str, Any],
                   published_ids: Optional[Collection[str]] = None,
                   retired_ids: Optional[Collection[str]] = None) -> Dict[str, Any]:
    """The archived PhaseProduct-board entry `pp_entry` names, when this order-finding result (`kind`) may take it as its
    input; raises `PPInputRefused` otherwise. Any participant's entry may be taken, the submitter's own included. It must
    not be retired, and be archived and published (`published_ids`, the publisher's own list, when given), on the
    PhaseProduct board, of the same policy (digest, mode and route) and priced alike on every axis that re-prices the
    PhaseProduct row (`pp_row_differences`), so the only thing this entry adds is its order-finding design. The full-board
    primitive (catalyticB2, or the uniform leaf) is one of those axes: a design that declares it names an entry that holds
    the same one, and a mismatch either way is refused with the other `pp_row_differences`."""      # freeing:b2-lift
    short = pp_entry[:12]
    if not HEAD.fullmatch(pp_entry):
        raise PPInputRefused(f"phaseProductEntry must be a 40-hex submission id, not {pp_entry!r} (R:pp-input-form)")
    if retired_ids is not None and pp_entry in retired_ids:            # a retired entry is no longer among the published ids
        raise PPInputRefused(f"phaseProductEntry names {short}, which an operator retired; name an entry that is on the "
                             "PhaseProduct board (R:pp-input-retired)")
    parent = next((p for p in index["policies"] if p["policy_id"] == pp_entry), None)
    if parent is None or (published_ids is not None and pp_entry not in published_ids):
        raise PPInputRefused(f"phaseProductEntry names {short}, which is not an entry of the PhaseProduct board (no published "
                             "submission has that id). Submit the PhaseProduct policy first, then name its pull request's "
                             "head commit (R:pp-input-unknown)")
    if parent.get("board") != "pp" or "pp" not in entry_boards(parent):
        raise PPInputRefused(f"phaseProductEntry names {short}, which has no row on the PhaseProduct board; name the "
                             "PhaseProduct entry itself (R:pp-input-board)")
    if entry_route(parent) != route or parent["digest"] != digest or parent["mode"] != mode:
        raise PPInputRefused(f"phaseProductEntry names {short}, whose policy is not this one; an order-finding submission "
                             "keeps the PhaseProduct entry's bands, tables and tree exactly and adds only its design "
                             "(R:pp-input-policy)")
    differ = pp_row_differences(entry_kind(parent), {**{axis: kind.get(axis) for axis in KIND_DEFAULT},
                                                     "overflow": kind.get("overflow")})          # shave
    if differ:
        raise PPInputRefused(f"phaseProductEntry names {short}, which is priced differently on {differ}; an order-finding "
                             "submission takes the PhaseProduct entry as it is and declares the same adder, leaf, "
                             "primitive and overflow mode (R:pp-input-kind)")
    return parent


def check_pp_reuse(checkout: Path, v: Dict[str, Any], pp_entry: str) -> None:
    """What the verification took from the PhaseProduct entry (`ppEntry`, written by the verifier) is the entry's own
    archived evidence, unchanged: the mirror envelope, and for a tree the kernel proofs it did not run again, with the
    axiom reports it copied for them (the obligations in the namespace of each proof's theorem) and the ForShor commit
    its envelope's kernel record names. Raises `PPInputRefused`."""
    receipt = v.get("ppEntry")
    if receipt is None:
        return
    if not isinstance(receipt, dict) or receipt.get("id") != pp_entry or not isinstance(receipt.get("reused"), list):
        raise PPInputRefused("the verification names another PhaseProduct entry than the submitted file (R:pp-input-policy)")
    try:
        archived = json.loads((checkout / DIR / pp_entry / "verification.json").read_text())
    except (OSError, ValueError):
        raise ArchiveRefused(f"the archived verification of {pp_entry[:12]} could not be read") from None
    for stage in receipt["reused"]:
        key = "envelope" if stage in ("mirror", "palette") else REUSED_TREE_PROOFS.get(stage)
        if key is None:
            raise PPInputRefused(f"the verification says it reused {stage!r}, which nothing reuses (R:pp-input-policy)")
        if v.get(key) != archived.get(key):
            raise PPInputRefused(f"the verification's {key} is not the one archived with {pp_entry[:12]}, although it says it "
                                 "reused it (R:pp-input-policy)")
    proofs = [REUSED_TREE_PROOFS[stage] for stage in receipt["reused"] if stage in REUSED_TREE_PROOFS]
    for key in proofs:
        theorem = v[key].get("theorem") if isinstance(v.get(key), dict) else None
        namespace = f"{theorem.rpartition('.')[0]}." if isinstance(theorem, str) and "." in theorem else None
        mine, theirs = (_axioms_in(record, namespace) for record in (v, archived))
        if namespace is None or not mine or mine != theirs:
            raise PPInputRefused(f"the verification's axiom report for {key} is not the one archived with {pp_entry[:12]}, "
                                 "although it says it reused the proof (R:pp-input-policy)")
    if proofs and (_kernel_commit(v) is None or _kernel_commit(v) != _kernel_commit(archived)):
        raise PPInputRefused(f"the verification reused the kernel proofs of {pp_entry[:12]} at another ForShor commit than "
                             "the one they were checked at (R:pp-input-policy)")


def _axioms_in(v: Dict[str, Any], namespace: Optional[str]) -> Dict[str, Any]:
    """The axiom reports a verification records for the obligations in `namespace` (`"TreePolicyQubits."`)."""
    axioms = v.get("axioms")
    if namespace is None or not isinstance(axioms, dict):
        return {}
    return {name: a for name, a in axioms.items() if name.startswith(namespace)}


def _kernel_commit(v: Dict[str, Any]) -> Optional[str]:
    """The ForShor commit a tree verification's envelope records for its kernel run, or None."""
    try:
        commit = v["envelope"]["record"]["kernel"]["forshorCommit"]
    except (KeyError, TypeError):
        return None
    return commit if isinstance(commit, str) else None


def check_summary(v: Dict[str, Any], summary: Optional[str]) -> None:
    """`summary` is the file at the head commit (None: there is none). It must satisfy the rules, and the verification must carry exactly it, in both directions."""
    carried = v.get("summarySource")
    if summary is None and carried is None and "summarySha256" not in v:
        return
    if summary is None:
        raise ArchiveRefused("the verification carries a summary.tex that the pull request's head commit does not have")
    why = summary_tex.problem(summary.encode("utf-8"))
    if why:
        raise ArchiveRefused(f"{why} (cross-checking the verification against the head commit)")
    if carried is None:
        raise ArchiveRefused("the pull request's head commit has a summary.tex that the verification does not carry")
    if carried != summary or v.get("summarySha256") != sha256(summary):
        raise ArchiveRefused("the verification's summary.tex is not the file at the pull request's head commit")


def write_policy(checkout: Path, v: Dict[str, Any], *, login: str, pull: int, head_sha: str, run_id: str, source: str,
                 summary: Optional[str] = None, repository: str = REPOSITORY, duplicates: Optional[List[Dict[str, Any]]] = None,
                 published_ids: Optional[Collection[str]] = None, readout: str = "coherent",
                 primitive: Optional[str] = None, design: Optional[Dict[str, Any]] = None,
                 variant: Optional[Dict[str, Any]] = None, comparator: Optional[Dict[str, Any]] = None,
                 synthesis: Optional[Dict[str, Any]] = None,
                 full_primitive: Optional[str] = None,
                 aqft: Optional[Dict[str, Any]] = None, route: str = ROUTE_DEFAULT,
                 leaf: Optional[Dict[str, Any]] = None, adder: Optional[str] = None, negation: Optional[str] = None,
                 steps: Optional[Dict[str, Any]] = None,      # freeing:steps
                 check: Optional[Callable[[Dict[str, Any]], None]] = None, pp_entry: Optional[str] = None,
                 retired_ids: Optional[Collection[str]] = None, overflow: Optional[str] = None,
                 shave_digest: Optional[str] = None) -> bool:
    """Write the files and the index entry into the checkout. `check`, when given, is called with the planned variant
    (`{"primitiveFrom", "boards"}`) before anything is written, so a result the caller then refuses (pricing the variant
    the plan names) leaves no entry behind. Returns whether anything changed. Raises `ArchiveRefused` (`DuplicatePolicy` when `DUPLICATE_RULES`
    refuse a repeat). Repeats that the rules allow are appended to `duplicates`. `published_ids`: see `find_duplicates`.
    `variant`, when given, is filled with what the request must carry to match the entry (`primitiveFrom`, the earlier entry this one derives from, or None; and `boards`, the entry's boards), also when the entry was already archived:
    the archive and the published request must name the same boards.

    `readout` is this submission's readout design. Your own earlier copies of the policy go through `plan_readout_variant`: the same readout is still the repeat it has
    always been, the other readout is a variant of them and keeps their primitive, so it enters the full board alone. Only such a non-legacy entry records `readout` and
    `boards`; the default coherent entry is written exactly as it always was, and no archived row is backfilled.

    `primitive` is the declared synthesis primitive (`PRIMITIVE_T_SITE_KIND`; None is the default `rossSelinger`, which stamps nothing and is recorded as no key) and
    `design` the QFT design that was priced (None is no design). They are the same arrangement as `readout`, one axis each, and the planner now compares on all three:
    a repeat is the same policy priced the same way throughout. `negation` (None or `"scratch"`) is recorded as the key `negation` only when it is set. A primitive-bearing entry also records `tKind` -- the overlay's per-site axis, under its own name -- so the one durable record of an `adaptiveB3` price says it is an expectation; it records no number at all, and `check_entry` refuses an entry that would."""
    if not HEAD.fullmatch(head_sha):
        raise ArchiveRefused("the head commit is not a 40-hex sha")
    if not source.strip():
        raise ArchiveRefused("there is no Lean source to archive")
    if v.get("leanSha256") != sha256(source) or v.get("leanSource") != source:
        raise ArchiveRefused("the verification's Lean source is not the file at the pull request's head commit")
    check_summary(v, summary)
    entry = {"policy_id": head_sha, "digest": v["digest"], "mode": v["mode"], "board": v["board"], "sha256": sha256(source),
             "path": f"{DIR}/{head_sha}", "source": {"repository": repository, "pr_number": pull, "github_login": login, "run_id": str(run_id),
                                                      "created_at": v["createdAt"]}}
    if summary is not None:
        entry["summarySha256"] = sha256(summary)
    if route not in ROUTES:
        raise ArchiveRefused(f"unknown route {route!r}")
    if route != ROUTE_DEFAULT:
        entry["route"] = route
    kind = {"readout": readout, "primitive": primitive, "design": design, "comparator": comparator, "synthesis": synthesis,
            "fullPrimitive": full_primitive, "aqft": aqft, "leaf": leaf, "adder": adder}
    if negation is not None:
        kind["negation"] = negation
    if steps is not None:       # freeing:steps
        kind["steps"] = steps
    if overflow is not None:    # shave
        kind["overflow"] = overflow
    index = read_index(checkout)
    old = next((p for p in index["policies"] if p["policy_id"] == head_sha), None)
    if entry['board'] == 'ptp' and (old is None or published_ids is not None):
        _check_ptp_repeat(checkout, index, v, kind, head_sha, login, published_ids, retired_ids, shave_digest)
    if old is not None:
        if old["sha256"] != entry["sha256"] or old["digest"] != entry["digest"] or old.get("summarySha256") != entry.get("summarySha256"):
            raise ArchiveRefused(f"{head_sha} is already archived with a different policy")
        # The same file priced as a different RESULT is a different submission, and the three comparisons above cannot see
        # it: the source, the digest and the summary are all unchanged by a readout, a primitive or a design. Said
        # separately from "a different policy" for the reason census C20/C21 gives -- an operator reading a refused run has
        # to know which of the two it was, and they are different places to look.
        if entry_route(old) != route:
            raise ArchiveRefused(f"{head_sha} is already archived on the {entry_route(old)} route, not the {route} route")
        if entry_kind(old) != kind:
            raise ArchiveRefused(f"{head_sha} is already archived as a different result ({_kind_text(entry_kind(old))}, not {_kind_text(kind)})")
        if PP_ENTRY_KEY in old:
            # A re-run of a publication archived under the rule: the entry it names may have been retired since, so it is
            # checked again before it is handed to the publisher. An order-finding entry archived before the rule names
            # none and is published as it was written.
            check_pp_input(index, old[PP_ENTRY_KEY], digest=v["digest"], mode=v["mode"], route=route, kind=kind,
                           published_ids=published_ids, retired_ids=retired_ids)
        if variant is not None:
            variant["boards"], variant["primitiveFrom"] = entry_boards(old), None
            if PP_ENTRY_KEY in old:                                             # an order-finding entry names its PhaseProduct entry itself
                variant["primitiveFrom"] = old[PP_ENTRY_KEY]
            elif "pp" not in variant["boards"] and old["board"] in BOARDS_OF:   # a full-only entry: say which earlier entry it derives from, as when it was written
                try:
                    variant["primitiveFrom"] = plan_readout_variant(index, digest=v["digest"], mode=v["mode"], login=login, head_sha=head_sha, readout=readout,
                                                                    published_ids=published_ids, primitive=primitive, design=design, board=old["board"],
                                                                    comparator=comparator, synthesis=synthesis,
                                                                    full_primitive=full_primitive, aqft=aqft, leaf=leaf,
                                                                    adder=adder, negation=negation, steps=steps,
                                                                    overflow=overflow, shave_digest=shave_digest)
                except DuplicatePolicy:
                    pass
            if check is not None:
                check(dict(variant))
        return False
    repeats = find_duplicates(index, digest=v["digest"], mode=v["mode"], login=login, head_sha=head_sha,
                              published_ids=published_ids, shave_digest=shave_digest)
    primitive_from = None
    try:
        primitive_from = plan_readout_variant(index, digest=v["digest"], mode=v["mode"], login=login, head_sha=head_sha,
                                              readout=readout, published_ids=published_ids, primitive=primitive,
                                              design=design, board=entry["board"], comparator=comparator,
                                              synthesis=synthesis, full_primitive=full_primitive, aqft=aqft, leaf=leaf,
                                              adder=adder, negation=negation, steps=steps, designs_only=pp_entry is not None,
                                              overflow=overflow, shave_digest=shave_digest)
    except DuplicatePolicy:
        if DUPLICATE_RULES["same_participant"] == "refuse":     # the same readout: the repeat the rules have always refused
            raise
    else:
        repeats = [r for r in repeats if not r["sameParticipant"]]   # your own copies are all of the other readout, so this is a variant of them
    # The rule that new order-finding submissions take a PhaseProduct-board entry as their input: decided here, on the
    # compiled result kind and the archive, after the shape and own-repeat refusals above and before anything is written.
    of_axes = order_finding_axes(kind)
    parent = None
    if of_axes and pp_entry is None:
        raise PPInputRefused(f"this submission declares an order-finding design ({', '.join(of_axes)}), and an order-finding "
                             "submission takes a policy that is already on the PhaseProduct board: submit the PhaseProduct "
                             "policy first, then declare `def phaseProductEntry : String := \"<its pull request's head commit>\"` "
                             "beside the design (R:pp-input-missing)")
    if pp_entry is not None:
        if not of_axes:
            raise PPInputRefused("this submission declares `phaseProductEntry` but no order-finding design (a semiclassical "
                                 "readout, the HRS-PP-hybrid comparator, a full-run design, an approximate-QFT driver or a "
                                 "synthesis method); the PhaseProduct entry's own order-finding row already exists, so remove "
                                 "the declaration or add the design (R:pp-input-unused)")
        parent = check_pp_input(index, pp_entry, digest=v["digest"], mode=v["mode"], route=route, kind=kind,
                                published_ids=published_ids, retired_ids=retired_ids)
        check_pp_reuse(checkout, v, pp_entry)
    if parent is not None:
        # The named entry is the input, whoever submitted it; the planner above has only refused what this participant's
        # own design rows forbid. Another participant's copy of the policy is not a repeat of an order-finding design
        # built on it (the design is this entry's own): it is recorded below and never refused.
        primitive_from = pp_entry
        if variant_boards(entry["board"], kind, {**entry_kind(parent), "leaf": kind["leaf"]}) != ["full"]:   # one leaf class, as checked
            raise PPInputRefused(f"phaseProductEntry names {pp_entry[:12]}, which already holds this order-finding result; "
                                 "an order-finding submission adds a design the entry does not have (R:pp-input-repeat)")
    for repeat in repeats:
        if (parent is None or repeat["sameParticipant"]) \
                and DUPLICATE_RULES["same_participant" if repeat["sameParticipant"] else "other_participant"] == "refuse":
            raise DuplicatePolicy(repeat, "the archive's duplicate rules, while writing the entry")
        if duplicates is not None:
            duplicates.append(repeat)
    if kind != KIND_DEFAULT or primitive_from is not None:
        if primitive_from is None:
            boards = BOARDS_OF[entry["board"]]      # your first copy of this policy is its own primitive, on every board it enters
        else:
            earlier = entry_kind(next(p for p in index["policies"] if p["policy_id"] == primitive_from))
            boards = variant_boards(entry["board"], kind, {**earlier, "leaf": kind["leaf"]} if parent is not None else earlier)
            if not boards:                          # e.g. a readout on PhaseTripleProduct: the axis re-prices a board this policy does not enter
                raise ArchiveRefused(f"this result re-prices no board of a {entry['board']!r} policy")
        if negation is not None:
            # freeing:audit-fix B2 -- a scratch negation is priced on the standalone board alone (RULE-032): the request it is
            # archived beside carries that one board, so the entry occupies it and no other
            boards = [b for b in boards if b != "full"]
            if not boards:
                raise ArchiveRefused("a scratch negation is priced on the standalone board alone, and this result enters no such board")
        entry["readout"] = readout
        entry["boards"] = boards
        if primitive is not None:
            entry["primitive"] = primitive
            entry["tKind"] = PRIMITIVE_T_SITE_KIND[primitive]
        if design is not None:
            entry["design"] = {family: design[family] for family in sorted(design)}
        if comparator is not None:
            # Every key of the selection is stored: the required ones, then the registered optional ones the selection carries. A
            # key that is neither is refused, never dropped, so no entry is written without something the submission declared.
            unknown = sorted(set(comparator) - set(COMPARATOR_SELECTION_KEYS) - set(COMPARATOR_OPTIONAL_KEYS))
            if unknown:
                raise ArchiveRefused(f"unknown comparator selection key(s) {unknown}: the archive stores {list(COMPARATOR_SELECTION_KEYS)} "
                                     f"and the registered optional keys {list(COMPARATOR_OPTIONAL_KEYS)}")
            entry["comparator"] = {key: comparator[key] for key in COMPARATOR_SELECTION_KEYS
                                   + tuple(key for key in COMPARATOR_OPTIONAL_KEYS if key in comparator)}
        if synthesis is not None:
            entry["synthesis"] = {site: synthesis[site] for site in sorted(synthesis)}
            entry["tKind"] = MIXED_T_KIND if primitive == "catalyticB2" else "expected"     # freeing:audit-fix B3
        if full_primitive is not None:
            entry["fullPrimitive"] = full_primitive
            entry["fullPrimitiveTKind"] = FULL_PRIMITIVE_T_KIND[full_primitive]
        if aqft is not None:
            entry["aqft"] = json.loads(json.dumps(aqft))
        if leaf is not None:
            entry["leaf"] = json.loads(json.dumps(leaf))
        if adder is not None:
            entry["adder"] = adder
        if negation is not None:
            entry["negation"] = negation
        if steps is not None:       # freeing:steps
            entry["steps"] = {step: dict(steps[step]) for step in STEP_NAMES if step in steps}
        if overflow is not None:    # shave
            entry["overflow"] = overflow
            entry[SHAVE_DIGEST_KEY] = shave_digest
        if parent is not None:
            entry[PP_ENTRY_KEY] = pp_entry
    check_entry(entry)
    if variant is not None:
        variant["boards"], variant["primitiveFrom"] = entry_boards(entry), primitive_from
    if check is not None:
        check({"boards": entry_boards(entry), "primitiveFrom": primitive_from})
    folder = checkout / DIR / head_sha
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "Policy.lean").write_text(source)
    (folder / "policy.json").write_text(json.dumps({"digest": v["digest"], "mode": v["mode"], "board": v["board"], "policy": v["policy"]}, indent=1) + "\n")
    if summary is not None:
        (folder / "summary.tex").write_bytes(summary.encode("utf-8"))   # verbatim: bytes, so no newline is translated
    stored = {k: val for k, val in v.items() if k not in ("leanSource", "summarySource")}   # the sources are already stored as Policy.lean and summary.tex
    (folder / "verification.json").write_text(json.dumps(stored, indent=1) + "\n")
    index["policies"] = sorted(index["policies"] + [entry], key=lambda p: (p["source"].get("created_at") or "", p["policy_id"]))
    (checkout / INDEX_PATH).write_text(json.dumps(index, indent=1) + "\n")
    return True


def _env(token: Optional[str]) -> Dict[str, str]:
    """The token is only ever in the child's environment, never in argv or a remote URL (as `publish.refresh_archive` does)."""
    env = dict(os.environ)
    if token:
        basic = base64.b64encode(f"x-access-token:{token}".encode()).decode()
        env.update(GIT_CONFIG_COUNT="1", GIT_CONFIG_KEY_0="http.https://github.com/.extraheader", GIT_CONFIG_VALUE_0=f"AUTHORIZATION: basic {basic}")
    return env


def _git(checkout: Path, *args: str, env: Optional[Dict[str, str]] = None, check: bool = True) -> subprocess.CompletedProcess:
    return subprocess.run(["git", "-C", str(checkout), *args], env=env, check=check, text=True, capture_output=True)


def archive_policy(checkout: Path, v: Dict[str, Any], *, login: str, pull: int, head_sha: str, run_id: str, source: str, summary: Optional[str] = None,
                   token: Optional[str] = None, remote: str = "origin", attempts: int = 4, repository: str = REPOSITORY,
                   published_ids: Optional[Collection[str]] = None, readout: str = "coherent",
                   primitive: Optional[str] = None, design: Optional[Dict[str, Any]] = None,
                   comparator: Optional[Dict[str, Any]] = None, synthesis: Optional[Dict[str, Any]] = None,
                   full_primitive: Optional[str] = None,
                   aqft: Optional[Dict[str, Any]] = None,
                   route: str = ROUTE_DEFAULT, leaf: Optional[Dict[str, Any]] = None, adder: Optional[str] = None,
                   negation: Optional[str] = None, steps: Optional[Dict[str, Any]] = None,      # freeing:steps
                   check: Optional[Callable[[Dict[str, Any]], None]] = None, pp_entry: Optional[str] = None,
                   retired_ids: Optional[Collection[str]] = None, overflow: Optional[str] = None,
                   shave_digest: Optional[str] = None) -> Dict[str, Any]:
    """Add the policy to `BRANCH` and push, starting each attempt from the branch's current tip (a competing archive push is retried, not merged).
    `checkout` is a clone with `remote`; returns `{"path", "commit", "added", "duplicates", "primitiveFrom", "boards"}` (the earlier submissions of the same policy that the rules allowed; the earlier entry this one is a variant of, and the boards the entry occupies: the published request must carry the same).
    `readout`, `primitive` and `design` are passed to `write_policy`, which decides there what an earlier copy of the policy priced another way means."""
    env = _env(token)
    last = ""
    for _ in range(attempts):
        _git(checkout, "fetch", "--depth=1", remote, BRANCH, env=env)
        _git(checkout, "checkout", "--detach", "FETCH_HEAD")
        duplicates: List[Dict[str, Any]] = []
        variant: Dict[str, Any] = {}
        if not write_policy(checkout, v, login=login, pull=pull, head_sha=head_sha, run_id=run_id, source=source, summary=summary, repository=repository,
                            duplicates=duplicates, published_ids=published_ids, readout=readout, primitive=primitive, design=design, variant=variant,
                            **({"comparator": comparator} if comparator is not None else {}),
                            **({"synthesis": synthesis} if synthesis is not None else {}),
                            **({"full_primitive": full_primitive} if full_primitive is not None else {}),
                            **({"aqft": aqft} if aqft is not None else {}),
                            **({"route": route} if route != ROUTE_DEFAULT else {}),
                            **({"leaf": leaf} if leaf is not None else {}),
                            **({"adder": adder} if adder is not None else {}),
                            **({"negation": negation} if negation is not None else {}),
                            **({"steps": steps} if steps is not None else {}),      # freeing:steps
                            **({"overflow": overflow, "shave_digest": shave_digest} if overflow is not None else {}),   # shave
                            **({"check": check} if check is not None else {}),
                            **({"pp_entry": pp_entry} if pp_entry is not None else {}),
                            **({"retired_ids": retired_ids} if retired_ids is not None else {})):
            tip = _git(checkout, "rev-parse", "HEAD").stdout.strip()
            return {"path": f"{DIR}/{head_sha}", "commit": tip, "added": False, "duplicates": [], **variant}
        _git(checkout, "add", INDEX_PATH, f"{DIR}/{head_sha}")
        _git(checkout, "-c", "user.name=forshor-results", "-c", "user.email=forshor-results@users.noreply.github.com", "commit", "-q", "-m",
             f"Archive policy submission {head_sha[:12]} (PR #{pull}, {login})")
        pushed = _git(checkout, "push", remote, f"HEAD:refs/heads/{BRANCH}", env=env, check=False)
        if pushed.returncode == 0:
            return {"path": f"{DIR}/{head_sha}", "commit": _git(checkout, "rev-parse", "HEAD").stdout.strip(), "added": True,
                    "duplicates": duplicates, **variant}
        last = (pushed.stderr or "").strip().splitlines()[-1:] and (pushed.stderr or "").strip().splitlines()[-1] or "push failed"
    raise RuntimeError(f"could not push the archive after {attempts} attempts: {last[:300]}")


# ---------------------------------------------------------------- ForShor-Rust append-only archive
RUST_VERIFICATION_SCHEMA = "forshor.rust-policy-verification/v1"
RUST_SOURCE_PATH = "Submission/policy.json"
RUST_SUMMARY_PATH = "Submission/summary.tex"


def write_rust_policy(
    checkout: Path,
    v: Dict[str, Any],
    *,
    login: str,
    pull: int,
    head_sha: str,
    run_id: str,
    source: str,
    summary: Optional[str] = None,
    repository: str = REPOSITORY,
) -> bool:
    """Strictly append-only archive write for a verified ForShor-Rust submission.

    Preserves every existing historical entry in `leaderboard/policy-submissions.json`
    byte-for-byte without backfilling or altering legacy schemas.
    """
    if not HEAD.fullmatch(head_sha):
        raise ArchiveRefused("the head commit is not a 40-hex sha")
    if v.get("schema") != RUST_VERIFICATION_SCHEMA:
        raise ArchiveRefused(f"unexpected verification schema {v.get('schema')!r}")
    if not source.strip():
        raise ArchiveRefused("there is no submission source to archive")
    src_sha = sha256(source)
    if v.get("sourceSha256") != src_sha or v.get("sourceText") != source:
        raise ArchiveRefused("the verification's source does not match the file at the pull request's head commit")
    check_summary(v, summary)

    entry: Dict[str, Any] = {
        "policy_id": head_sha,
        "digest": v["digest"],
        "mode": v["mode"],
        "board": v["board"],
        "sha256": src_sha,
        "path": f"{DIR}/{head_sha}",
        "sourceFormat": v.get("sourceFormat") or "policy.json",
        "forshorRustVersion": (v.get("forshorRust") or {}).get("version"),
        "source": {
            "repository": repository,
            "pr_number": pull,
            "github_login": login,
            "run_id": str(run_id),
            "created_at": v["createdAt"],
        },
    }
    if v.get("boards"):
        entry["boards"] = list(v["boards"])
    if summary is not None:
        entry["summarySha256"] = sha256(summary)
    bare = [k for k in BARE_PRICE_KEYS if k in entry]
    if bare:
        raise ArchiveRefused(f"archive entry must never carry bare price keys: {bare}")

    index = read_index(checkout)
    old = next((p for p in index["policies"] if p["policy_id"] == head_sha), None)
    if old is not None:
        if old.get("sha256") != entry["sha256"] or old.get("digest") != entry["digest"] or old.get("summarySha256") != entry.get("summarySha256"):
            raise ArchiveRefused(f"{head_sha} is already archived with a different policy")
        return False

    folder = checkout / DIR / head_sha
    folder.mkdir(parents=True, exist_ok=True)
    source_filename = "Policy.lean" if v.get("sourceFormat") == "Policy.lean" else "Submission.policy.json"
    (folder / source_filename).write_text(source, encoding="utf-8")
    (folder / "policy.json").write_text(
        json.dumps(
            {
                "digest": v["digest"],
                "mode": v["mode"],
                "board": v["board"],
                "policy": v["policy"],
                "canonicalSubmission": v.get("canonicalSubmission"),
            },
            indent=1,
        ) + "\n",
        encoding="utf-8",
    )
    if summary is not None:
        (folder / "summary.tex").write_bytes(summary.encode("utf-8"))
    stored = {k: val for k, val in v.items() if k not in ("sourceText", "summarySource")}
    (folder / "verification.json").write_text(json.dumps(stored, indent=1) + "\n", encoding="utf-8")

    # Strictly append-only: preserve all existing historical entries untouched.
    existing = list(index["policies"])
    index["policies"] = sorted(
        existing + [entry],
        key=lambda p: (p["source"].get("created_at") or "", p["policy_id"]),
    )
    (checkout / INDEX_PATH).parent.mkdir(parents=True, exist_ok=True)
    (checkout / INDEX_PATH).write_text(json.dumps(index, indent=1) + "\n", encoding="utf-8")
    return True


def archive_rust_policy(
    checkout: Path,
    v: Dict[str, Any],
    *,
    login: str,
    pull: int,
    head_sha: str,
    run_id: str,
    source: str,
    summary: Optional[str] = None,
    token: Optional[str] = None,
    remote: str = "origin",
    attempts: int = 4,
    repository: str = REPOSITORY,
) -> Dict[str, Any]:
    """Append a verified ForShor-Rust submission to `submission-results` with retry on push conflict."""
    env = _env(token)
    last = ""
    for _ in range(attempts):
        _git(checkout, "fetch", "--depth=1", remote, BRANCH, env=env)
        _git(checkout, "checkout", "--detach", "FETCH_HEAD")
        if not write_rust_policy(
            checkout,
            v,
            login=login,
            pull=pull,
            head_sha=head_sha,
            run_id=run_id,
            source=source,
            summary=summary,
            repository=repository,
        ):
            tip = _git(checkout, "rev-parse", "HEAD").stdout.strip()
            return {"path": f"{DIR}/{head_sha}", "commit": tip, "added": False, "boards": v.get("boards") or [v["board"]]}
        _git(checkout, "add", INDEX_PATH, f"{DIR}/{head_sha}")
        _git(
            checkout,
            "-c", "user.name=forshor-results",
            "-c", "user.email=forshor-results@users.noreply.github.com",
            "commit", "-q", "-m",
            f"Archive ForShor-Rust policy submission {head_sha[:12]} (PR #{pull}, {login})",
        )
        pushed = _git(checkout, "push", remote, f"HEAD:refs/heads/{BRANCH}", env=env, check=False)
        if pushed.returncode == 0:
            return {
                "path": f"{DIR}/{head_sha}",
                "commit": _git(checkout, "rev-parse", "HEAD").stdout.strip(),
                "added": True,
                "boards": v.get("boards") or [v["board"]],
            }
        last = (pushed.stderr or "").strip().splitlines()[-1:] and (pushed.stderr or "").strip().splitlines()[-1] or "push failed"
    raise RuntimeError(f"could not push the archive after {attempts} attempts: {last[:300]}")

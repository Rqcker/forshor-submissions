"""The PhaseTripleProduct option route (rule-freeing rows F2 and F3): what `intake_v2` does with a PTP source that declares
`submittedPhaseLeaf := .rotations m` or `submittedPrimitive := .catalyticB2`.

`intake_v2` calls the functions below from a few marked hunks; the logic is here so that the shared file only dispatches.
The route is the readout route's SLOT (the verifier job asks for `--qualify-readout` whenever the source declares a leaf or
a full-board primitive, and the ForShor PTP executable has no readout argument: it prints the same document either way), but
nothing of the measured readout applies: the semiclassical readout, the HRS-PP-hybrid comparator, an approximate-QFT driver,
a full-run design and the bit-sliced adder all stay what they were on PhaseTripleProduct, refused with the old words.

    option_of(source)          "leaf" | "primitive" | None, from the source gate's own recognisers
    admits(source)             whether a PTP source on the readout route is one of those two options and nothing more
    gate_selections(...)       the compiled document is the option the file declares and nothing else (bindings)
    qualification_record(...)  the receipt's local* keys, priced once at verification so the boards' refusals are the verifier's
    bind_publication(...)      at publication: the receipt's record re-derived from the compiled export and the source
    build_primitive_request()  the publish request of a B2 row (board Q + catalyst slots), priced like any other request

Fail closed: every refusal is an `intake_v2.Refused` (or a `ValueError` whose message starts with its class).
"""
from __future__ import annotations

import hashlib
from typing import Any, Dict, Optional

from . import ptp_leaf_overlay, ptp_primitive_overlay

#: The compiled selector `PrimitiveSynthesis.attest .catalyticB2 .ptp` prints.
SELECTION = {"schema": "forshor.primitive-selection/v1", "scope": "ptp", "backend": "catalytic-b2"}
#: The receipt keys of the B2 option (the leaf option keeps `localPhaseLeafQualification`, as PhaseProduct's does).
PRIMITIVE_RECORD_KEY = "localPtpPrimitiveQualification"
PREPARATION_KEY = "localPtpPrimitivePreparation"
STANDING_REFUSAL = "primitive qualification is local only; publishing is not enabled"


def _iv():
    import intake_v2
    return intake_v2


def option_of(source: str) -> Optional[str]:
    """`"leaf"` (a printed `.rotations m`), `"primitive"` (`.catalyticB2` in its shipped form) or None. Raises `Refused` with
    the gate's own message for a leaf form the gate does not admit."""
    iv = _iv()
    leaf = iv.leaf_declared(source)
    if leaf is not None and iv._leaf_of_declaration(leaf).printed:
        return "leaf"
    return "primitive" if iv.full_board_primitive_declared(source) == "catalyticB2" else None


def admits(source: str) -> bool:
    """Whether a PhaseTripleProduct source asking for the readout route's build is one of the two options and declares
    nothing the PhaseTripleProduct board does not price: no semiclassical readout, hybrid comparator, approximate-QFT
    driver, full-run design (measured or coherent) or sliced adder. False sends the caller to the refusal it always had."""
    iv = _iv()
    from scripts.ci.policy_source import declared_readout
    try:
        if option_of(source) is None or declared_readout(source) != "coherent":
            return False
        return not (iv.comparator_declared(source) or iv.aqft_declared(source) or iv.check_legacy_full_run_source(source)
                    or iv.coherent_design_declared(source) or iv.sliced_declared(source))
    except (iv.Refused, ValueError):
        return False


def check_primitive_binding(document: Any) -> None:
    """The compiled selector is exactly the one `.catalyticB2` prints on the PhaseTripleProduct scope. Raises `Refused`."""
    iv = _iv()
    present = isinstance(document, dict) and iv.PRIMITIVE_KEY in document
    if not present:
        raise iv.Refused("format", f"{iv.FULL_BOARD_PRIMITIVE_MISMATCH}: the file declares .catalyticB2 and the export names none")
    if document[iv.PRIMITIVE_KEY] != SELECTION:
        raise iv.Refused("format", f"{iv.FULL_BOARD_PRIMITIVE_MISMATCH}: the file declares .catalyticB2 and the export names "
                                   f"{document[iv.PRIMITIVE_KEY]!r}")


def gate_selections(lean_text: str, doc: Dict[str, Any]) -> None:
    """Everything the route holds a compiled PhaseTripleProduct document to against the source that declares it: the leaf
    (or the primitive) is the one the file declares, nothing else of the readout route is named, and the rest passes the
    coherent export gate. The twin of `intake_v2.gate_readout_selections`. Raises `Refused`."""
    iv = _iv()
    iv.check_comparator_binding(doc, False)
    iv.check_aqft_binding(doc, False)
    leaf = iv.check_leaf_binding(doc, iv.leaf_declared(lean_text))
    if leaf is not None:
        iv.check_leaf_beside(doc)
    if iv.full_board_primitive_declared(lean_text):
        check_primitive_binding(doc)
    elif iv.PRIMITIVE_KEY in doc:
        raise iv.Refused("format", iv.PRIMITIVE_EXPORT_REFUSAL)
    if leaf is not None and iv.PRIMITIVE_KEY in doc:
        raise iv.Refused("format", "R:leaf-twice: a PhaseTripleProduct leaf and `submittedPrimitive` both choose the leaf of "
                                   "the run; declare one of them")
    iv.require_legacy_export(iv.check_coherent_export, iv.phase_leaf.without_leaf(iv.without_primitive(doc)))


def _source_sha(source: str) -> str:
    return hashlib.sha256(source.encode("utf-8")).hexdigest()


def _primitive_record(policy, printed: Dict[str, Any], lean_source: str) -> Dict[str, Any]:
    """The B2 option as the verifier binds it: the selector, the evidence `primitive_overlay.bind_compiled_primitive`
    derives, and the rule that prices it. Re-derived and compared at publication."""
    iv = _iv()
    check_primitive_binding(printed)
    return {"primitive": "catalyticB2", "board": "ptp", "selection": dict(printed[iv.PRIMITIVE_KEY]),
            "evidence": iv.bind_qualified_primitive(policy, printed, lean_source),
            "pricingRule": ptp_primitive_overlay.RULE, "ruleSha256": ptp_primitive_overlay.rule_fingerprint(),
            "sourceSha256": _source_sha(lean_source)}


def is_af_document(document: Any) -> bool:
    from . import shave_ir
    return (isinstance(document, dict) and document.get("schema") == shave_ir.DOCUMENT_SCHEMA_V2
            and document.get("policy_schema") == shave_ir.PTP_DOCUMENT_SCHEMA)


def _af_qualification(policy, printed, lean_source):
    """Price the printed grid and controlled slices, not a grow-mode catalyst schedule."""
    iv = _iv()
    from . import engine, mapping, pricing, canon
    iv.check_overflow_binding(printed, iv.overflow_declared(lean_source))
    gate_selections(lean_source, printed)
    provider = iv.shave_document(engine.load(), printed, "ptp", lean_source)
    if canon.policy_digest(policy.to_json()) != canon.policy_digest(provider.policy.to_json()):
        raise iv.Refused("forshor", "R:shave-binding: the triple product uses different bands")
    receipt = {"localReadoutQualification": {"mode": "coherent", "evidence": None}}
    options = {}
    if iv.PRIMITIVE_KEY in printed:
        options["primitive"] = dict(printed[iv.PRIMITIVE_KEY])
        receipt[PRIMITIVE_RECORD_KEY] = {"selection": options["primitive"], "sourceSha256": _source_sha(lean_source),
                                         "irSha256": canon.sha256_hex(printed["shave_ptp_ir"]),
                                         "kickSha256": canon.sha256_hex(printed["shave_kick"]),
                                         "kick": provider.ir_agreement["kick"]}
    elif iv.LEAF_KEY in printed:
        options["leaf"] = iv.compiled_leaf(printed)
        receipt["localPhaseLeafQualification"] = iv.leaf_qualification(printed)
    try:
        pricing.price_views(provider, "verification", mapping.DESIGN_DELTA, ["ptp"], **options)
    except ValueError as error:
        raise iv.Refused("forshor", str(error)) from error
    return receipt


def qualification_record(policy, printed: Dict[str, Any], lean_source: str) -> Dict[str, Any]:
    """The `local*Qualification` keys of a PhaseTripleProduct option verification. The option is priced here once (a dry
    run, nothing published) so a price the board refuses is refused by its own class at verification, never at publication.
    `localReadoutQualification` carries the coherent mode and no evidence: it is the marker every qualified-route receipt has
    (it is what holds the receipt to a trusted origin at publication), and a PhaseTripleProduct route has no measured arm.
    Raises `Refused`, `Incomplete`."""
    iv = _iv()
    from . import mapping, pricing
    if is_af_document(printed):
        return _af_qualification(policy, printed, lean_source)
    out: Dict[str, Any] = {"localReadoutQualification": {"mode": "coherent", "evidence": None}}
    what = "this PhaseTripleProduct option is not priced"
    try:
        if (leaf_record := iv.leaf_qualification(printed)) is not None:
            what = iv.LEAF_PRICE_REFUSAL.replace("PhaseProduct", "PhaseTripleProduct")
            leaf = iv.compiled_leaf(printed)
            pricing.price_views(policy, "verification", mapping.DESIGN_DELTA, ["ptp"], leaf=leaf)
            out["localPhaseLeafQualification"] = leaf_record
        elif isinstance(printed, dict) and iv.PRIMITIVE_KEY in printed:
            out[PRIMITIVE_RECORD_KEY] = _primitive_record(policy, printed, lean_source)
            out[PREPARATION_KEY] = iv.b2_preparation_result(policy)
            from . import b2_preparation
            prepared = b2_preparation.bind(out[PREPARATION_KEY], policy)
            for delta in mapping.DELTA_KEYS:
                pricing.price_views(policy, "verification", delta, ["ptp"], primitive=printed[iv.PRIMITIVE_KEY],
                                    preparation=prepared.get(delta), board_q=True)
    except ValueError as error:
        raise iv.Refused("format", f"{what}: {error}") from error
    return out


def involved(v: Dict[str, Any], printed: Any) -> bool:
    """Whether a receipt for a PhaseTripleProduct document has anything to do with the B2 option: the export names the
    selector, the receipt carries the option's records, or the source declares it. Any one is enough to hold the receipt to
    `bind_publication`, so a receipt cannot shed the selector (or keep the records) and publish as the plain row."""
    iv = _iv()
    source = v.get("leanSource")
    return ((isinstance(printed, dict) and iv.PRIMITIVE_KEY in printed) or PRIMITIVE_RECORD_KEY in v or PREPARATION_KEY in v
            or (isinstance(source, str) and iv.full_board_primitive_declared(source) == "catalyticB2"))


def needs_origin(v: Dict[str, Any], printed: Any) -> bool:
    """Whether a receipt for a PhaseTripleProduct document carries an option (a leaf or the B2 selector) in any of its parts,
    so that it is held to the trusted-origin rule whether or not the qualified-route marker is still on it."""
    iv = _iv()
    if not (ptp_leaf_overlay.is_ptp_document(printed) or is_af_document(printed)):
        return False
    return (involved(v, printed) or iv.phase_leaf.LEAF_KEY in printed or "localPhaseLeafQualification" in v
            or "localReadoutQualification" in v)


def bind_publication(v: Dict[str, Any], printed: Dict[str, Any], policy) -> tuple:
    """`(selection, preparation)` of a B2 receipt at publication (the caller asks only when `involved`): the
    receipt's record must equal the one re-derived from the compiled export and the source, and the catalyst preparation
    words are bound again (`b2_preparation.bind`). Raises `Refused`."""
    iv = _iv()
    if not isinstance(printed, dict) or iv.PRIMITIVE_KEY not in printed:
        raise iv.Refused("format", STANDING_REFUSAL)         # called only when `involved`: the selector is missing from the export
    source = v.get("leanSource")
    if not isinstance(v.get(PRIMITIVE_RECORD_KEY), dict) or not isinstance(source, str) or iv.full_board_primitive_declared(source) is None:
        raise iv.Refused("format", STANDING_REFUSAL)
    if is_af_document(printed):
        checked = _af_qualification(policy, printed, source)
        if checked[PRIMITIVE_RECORD_KEY] != v[PRIMITIVE_RECORD_KEY] or PREPARATION_KEY in v:
            raise iv.Refused("forshor", "the AF triple-product catalyst receipt disagrees with the compiled circuit")
        return dict(printed[iv.PRIMITIVE_KEY]), None
    try:
        record = _primitive_record(policy, printed, source)
    except (ValueError, TypeError, KeyError, AttributeError) as error:
        raise iv.Refused("forshor", str(error)) from error
    if record != v[PRIMITIVE_RECORD_KEY]:
        raise iv.Refused("forshor", f"{iv.FULL_BOARD_PRIMITIVE_MISMATCH}: the receipt's primitive evidence is not the one "
                                    "re-derived from the compiled export and the source")
    from . import b2_preparation
    try:
        prepared = b2_preparation.bind(v.get(PREPARATION_KEY), policy)
    except (ValueError, TypeError, KeyError, AttributeError) as error:      # a malformed receipt part is a refusal, not a crash
        raise iv.Refused("forshor", str(error)) from error
    return dict(printed[iv.PRIMITIVE_KEY]), prepared


def build_primitive_request(policy_json: Dict[str, Any], *, selection: Dict[str, Any], preparation: Dict[str, Any],
                            **request_args) -> Dict[str, Any]:
    """The publish request of a PhaseTripleProduct B2 row: the `ptp` board alone, at the four deltas, each with its own
    catalyst preparation, the row's Q the board's plus the catalyst's slots. No `verification.primitive` (the site's
    verification block has no such field; the panel's `primitive` block carries the price)."""
    from . import request
    return request._build_request(policy_json, primitive=selection, preparation=preparation, board_q=True, **request_args)

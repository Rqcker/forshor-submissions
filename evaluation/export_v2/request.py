"""A `forshor.publish/v2` request for one accepted policy: what policy intake in CI will send to the publisher.

The policy is priced at all four deltas on the boards it enters (a PhaseProduct policy: pp and full; a PhaseTripleProduct
policy: ptp only). The request is refused here, before any compute is spent on a hopeless one, if the policy has no valid
STO mirror evidence: only an accepted policy is ever published.

A compiled full-run QFT design, where one is present, applies to the `mapping.DESIGN_DELTA` panel alone -- the one
precision that surface is qualified at -- and the other three deltas are priced exactly as they are without it.

An HRS-PP-hybrid submission is the one exception to "all four deltas": its full-board row is priced at
`mapping.HYBRID_DELTA` (1e-2) only, and its PhaseProduct rows at all four deltas, as every PhaseProduct policy's are."""
from __future__ import annotations

from hashlib import sha256
import json
import re
from typing import Any, Callable, Dict, List, Optional

from . import engine, epoch, full_run_design, mapping, pricing
from .canon import epoch_of, policy_digest, sha256_hex
from .evidence import EvidenceStore, forshor_from_seed, stomirror_from_envelope  # noqa: F401  (ForShor evidence for new runs comes with policy intake)

SUBMISSIONS_REPO = "zapatacomputing/forshor-submissions"


def boards_for(mode: str) -> List[str]:
    eng = engine.load()
    return ["pp", "full"] if mode == eng.tables.PAIR else ["ptp"]


def build_request(policy_json: Dict[str, Any], *, model: Dict[str, Any], store: EvidenceStore, head_sha: str, pull_number: int,
                  github_login: str, run_id: str, submitted_at: str, evaluated_at: str, archive_commit: str,
                  accepted_ids: List[str], evaluation_key: str, base_generation: str, number: int,
                  forshor: Optional[Dict[str, Any]] = None, primitive_from: Optional[str] = None,
                  log: Callable[[str], None] = lambda s: None, full_run: Optional[Dict[str, Any]] = None,
                  compiled: Optional[Dict[str, Any]] = None, provider=None,
                  sliced: Optional[Dict[str, Any]] = None,
                  negation: Optional[Dict[str, Any]] = None,      # freeing:I1
                  boards: Optional[List[str]] = None) -> Dict[str, Any]:      # freeing:I1
    """The coherent request. `full_run` is a coherent export's compiled exponent-only selection, bound and gated by
    the intake (`intake_v2.check_coherent_full_run_export`); its design is priced at `mapping.DESIGN_DELTA` by
    `qft_overlay` on the coherent run, exactly as `_build_request` prices any design. None (every other caller) builds the
    request it always built."""
    # A coherent export carrying an approximate-QFT driver or a PhaseProduct leaf (`compiled`, the publisher passes it
    # only then) is priced with it at every delta; without one this is the plain call.
    leaf = leaf_of(compiled) if compiled is not None else None
    aqft = aqft_of(without_leaf(compiled)) if compiled is not None else None
    return _build_request(policy_json, model=model, store=store, head_sha=head_sha, pull_number=pull_number,
                          github_login=github_login, run_id=run_id, submitted_at=submitted_at, evaluated_at=evaluated_at,
                          archive_commit=archive_commit, accepted_ids=accepted_ids, evaluation_key=evaluation_key,
                          base_generation=base_generation, number=number, forshor=forshor,
                          primitive_from=primitive_from, log=log, **({"full_run": full_run} if full_run is not None else {}),
                          **({"aqft": aqft} if aqft is not None else {}), **({"provider": provider} if provider is not None else {}),
                          **({"leaf": leaf} if leaf is not None else {}),
                          **({"sliced": sliced} if sliced is not None else {}),
                          **({"negation": negation} if negation is not None else {}),      # freeing:I1
                          **({"requested_boards": boards} if boards is not None else {}))      # freeing:I1


def build_measured_request(policy_json: Dict[str, Any], *, compiled, verifier_pin, lean_source, model,
                           primitive_from=None, stored_evidence=None, provider=None, **request_args) -> Dict[str, Any]:
    """The measured request: `publish_verification` prices a qualified measured receipt through this entry point.

    A compiled full-run selection is admitted here, and only here: the verifier emits one
    only beside a saved semiclassical readout. It must be well formed (`check_measured_full_run_export`), bound to
    the submitted source (`check_full_run_binding`), and convert through `readout_qft_overlay.design_of_measured`,
    which refuses by name a non-reference topology, a named profile, a rotation or phase-step backend and the
    `exponent` family. The design is then priced TOGETHER with the readout (`readout_qft_overlay.project`).

    `stored_evidence` is a stored receipt's evidence recorded under an earlier verifier pin (`readout_pins`, ruling
    the stored-receipt rule): it is admitted against the evidence re-derived here, and the request then carries the pair it was recorded
    under, as it did before the pin move.

    `provider` (a `pp_provider.PhaseProduct` that is not a band policy: a tree) prices the run through its own
    recursion; the document is its printed export view and the readout evidence is `provider.readout_evidence`'s. Nothing
    else differs."""
    from intake_v2 import Refused, check_full_run_binding
    from policy_options import check_measured_full_run_export
    from .readout_overlay import EPOCH, bind_compiled_readout
    from .readout_qft_overlay import design_of_measured

    full_primitive = full_primitive_of(compiled)
    compiled = without_full_primitive(compiled)
    # A declared PhaseProduct leaf is bound on its own (`phase_leaf`); every other binding rules on the export without it.
    leaf = leaf_of(compiled)
    compiled = without_leaf(compiled)
    aqft = aqft_of(compiled)
    from intake_v2 import measured_shave_profile
    profile = measured_shave_profile(compiled) if getattr(provider, "route", None) == SHAVE_OVERFLOW else None
    if profile is None:
        check_measured_full_run_export(compiled)
    try:
        check_full_run_binding(lean_source.decode("utf-8"), compiled)
    except Refused as error:
        raise ValueError(error.reason) from error
    selection = profile if profile is not None else full_run_design.selection_of(compiled)
    # A rotation-fallback selection is split first; what is left converts exactly as before.
    from .fallback_overlay import split_rotations
    from . import kick_overlay      # freeing:H3
    if profile is None:
        design_of_measured(split_rotations(kick_overlay.split_kicks(selection)[0])[0])
    eng = engine.load()
    policy = eng.tables.Policy.from_json(policy_json)
    if policy.mode != eng.tables.PAIR or epoch_of(model) != EPOCH:
        raise ValueError("measured pricing supports only PhaseProduct under the current epoch")
    evidence = (bind_compiled_readout(policy, compiled, verifier_pin=verifier_pin, lean_source=lean_source)
                if provider is None else provider.readout_evidence(compiled, verifier_pin, lean_source))
    if stored_evidence is not None:
        from .readout_pins import admit
        evidence = admit(stored_evidence, evidence, stored_evidence=True)
    if aqft and full_primitive and getattr(provider, "route", None) == SHAVE_OVERFLOW:
        # The archive intentionally encodes both spellings as catalyticB2. TreeMenu.t20jkCovered
        # requires the uniform *leaf* and the default primitive, so keep the source spelling for pricing.
        from intake_v2 import leaf_declared
        if (leaf_declared(lean_source.decode("utf-8")) or {}).get("form") == "uniform":
            request_args["af_uniform_leaf"] = True
    return _build_request(policy_json, model=model, readout=evidence, full_run=selection,
                          primitive_from=primitive_from, **({"provider": provider} if provider is not None else {}),
                          **({"full_primitive": full_primitive} if full_primitive is not None else {}), **request_args,
                          **({"aqft": aqft} if aqft is not None else {}), **({"leaf": leaf} if leaf is not None else {}))


#: A hybrid price is new by construction, so its readout evidence must name the current verifier pair (the stored-receipt rule admits
#: a recorded earlier pair for a stored plain measured receipt only).
HYBRID_NEEDS_CURRENT_READOUT = ("an HRS-PP-hybrid price is a new row: its readout evidence must name the current verifier "
                                "pin and readout rule, never a recorded earlier pair")


def build_hybrid_request(policy_json: Dict[str, Any], *, compiled, verifier_pin, lean_source, model,
                         provider=None, **request_args) -> Dict[str, Any]:
    """The HRS-PP-hybrid comparator's request: `publish_verification` prices a qualified hybrid receipt here.

    The compiled selection is bound here -- `intake_v2.compiled_comparator`, then
    `comparator_overlay.bind_compiled_hybrid(..., selection=)`, which on the measured route runs
    `readout_overlay.bind_compiled_readout` first, unchanged -- so the request carries evidence re-derived from the
    document and the source, never the receipt's. On the measured route its readout must name the current pair.

    The hybrid's full-board row is priced at `mapping.HYBRID_DELTA` (1e-2) only, with or without cuts, a design, a
    route, synthesis methods or a driver: its allowances are held to that delta's pool, and the request carries no
    full-board panel at the other three deltas (no design-free or other substitute price there). Its PhaseProduct rows
    are priced at all four deltas, as for every PhaseProduct policy. The full panel's evidence names the one selection
    the document declares, and that selection is `archive.comparator` (`archive_comparator_of`)."""
    from intake_v2 import Refused, check_full_run_binding, compiled_comparator, without_comparator
    from policy_options import check_coherent_export, check_measured_full_run_export
    from . import comparator_overlay
    from .readout_pins import is_recorded

    full_primitive = full_primitive_of(compiled)
    compiled = without_full_primitive(compiled)
    leaf = leaf_of(compiled)
    compiled = without_leaf(compiled)
    from intake_v2 import fallback_rotations
    # A driver on the hybrid is its cuts: the hybrid route binds the document with them restated
    # (`aqft_overlay.fold_into_hybrid`), and the declared driver is the archive's `aqft` key beside `comparator`.
    aqft = aqft_of(compiled)
    if aqft is not None:
        from intake_v2 import aqft_folded
        try:
            compiled = aqft_folded(compiled)
        except Refused as error:
            raise ValueError(error.reason) from error
    try:
        check_full_run_binding(lean_source.decode("utf-8"), compiled)
        # The selection's rotation backends are split off (priced as the expected price at DESIGN_DELTA); the hybrid
        # binds the document without them, exactly as without a fallback.
        printed = compiled
        compiled, rotations = fallback_rotations(compiled, hybrid=True)
        if leaf is not None:
            # Beside a declared leaf an explicit Ross-Selinger field is an override the leaf must see.
            from .full_leaf_overlay import leaf_scopes
            from .hybrid_compose import leaf_scopes   # freeing:H5 (the Step 4 method beside the hybrid's leaf)
            rotations = leaf_scopes(printed.get("submitted_full_run"), hybrid=True)
        selection = compiled_comparator(compiled)
    except Refused as error:
        raise ValueError(error.reason) from error
    if selection is None:
        raise ValueError("the compiled export selects no HRS-PP-hybrid comparator")
    # The ordinary export gates rule on the document without the hybrid's keys and without its design, which is the
    # hybrid's own (data / work / comparator families on ITS census), bound below by the overlay and never converted as
    # a reference design.
    (check_measured_full_run_export if selection["readout"] == "semiclassical" else check_coherent_export)(
        hybrid_gated(compiled))
    eng = engine.load()
    policy = eng.tables.Policy.from_json(policy_json)
    if policy.mode != eng.tables.PAIR or epoch_of(model) != comparator_overlay.EPOCH:
        raise ValueError("hybrid pricing supports only PhaseProduct under the current epoch")
    from . import hybrid_compose            # freeing:HC begin -- the old binder first, the fork where it refuses
    if getattr(provider, "route", None) == SHAVE_OVERFLOW:
        from intake_v2 import bind_comparator
        # The ordinary hybrid gate sets catalytic phase steps aside. AF prices them in its own
        # scope map, using the original selection rather than the gate's stripped QFT-only view.
        from . import shave_cut_design
        if full_run_design.KEY in printed:
            stripped, _ = shave_cut_design.split_run(printed[full_run_design.KEY], selection["readout"] == "coherent")
            if stripped:
                request_args["full_run"] = stripped
        if verifier_pin != comparator_overlay.VERIFIER_PIN:
            raise ValueError("ancilla-free hybrid requires the pinned comparator verifier")
        try:
            bound = bind_comparator(policy, compiled, lean_source.decode("utf-8"), provider=provider)
        except Refused as error:
            raise ValueError(error.reason) from error
    else:
        bound = (hybrid_compose.bind_compiled_hybrid(policy, compiled, verifier_pin=verifier_pin,
                                                     lean_source=lean_source, selection=selection) if provider is None
                 else hybrid_compose.bind_provider_hybrid(provider, compiled, lean_source=lean_source, selection=selection))
        # freeing:HC end
        # freeing:A1 begin
        from . import steps_compose
        steps_compose.attach_steps(bound, compiled)
        # freeing:A1 end
    readout = bound.evidence.get("readout") if bound.readout == "measured" else None
    if readout is not None and is_recorded(readout):
        raise ValueError(HYBRID_NEEDS_CURRENT_READOUT)
    return _build_request(policy_json, model=model, readout=readout, hybrid=bound, fallback=rotations or None,
                          **({"provider": provider} if provider is not None else {}),
                          **({"full_primitive": full_primitive} if full_primitive is not None else {}), **request_args,
                          **({"aqft_hybrid": aqft} if aqft is not None else {}), **({"leaf": leaf} if leaf is not None else {}))


def bind_provider_hybrid(provider, document, *, lean_source: bytes, selection=None):
    """`comparator_overlay.bind_compiled_hybrid` for a provider's document (a tree's): the census checked against the
    provider's own reserves and peaks (`hybrid_census`), the readout evidence from `provider.readout_evidence`, and the
    design and route admitted by the overlay, as it admits a band policy's."""
    from . import comparator_overlay, hybrid_census
    bound = hybrid_census.bind_compiled_hybrid(provider.policy, document, verifier_pin=comparator_overlay.VERIFIER_PIN,
                                                lean_source=lean_source, selection=selection, provider=provider)
    admitted = comparator_overlay.check_design(bound.design, bound.readout, bound, bound.scaled_route)
    bound.evidence["verdict"] = admitted["verdict"]
    return bound


def hybrid_gated(compiled: Dict[str, Any]) -> Dict[str, Any]:
    """What the ordinary export gates rule on for a hybrid export: the document without the hybrid's keys and without
    `submitted_full_run` (the hybrid's design, bound by `comparator_overlay`)."""
    from intake_v2 import AQFT_KEY, FULL_RUN_KEY, without_comparator
    return {k: v for k, v in without_comparator(compiled).items() if k not in (FULL_RUN_KEY, AQFT_KEY)}


#: The request rule for a hybrid's full board (the site's `parsePublishRequest` states the same).
HYBRID_FULL_PANEL_RULE = (f"an HRS-PP-hybrid submission's full board is the single delta {mapping.HYBRID_DELTA} panel, "
                          "and it carries the hybrid")


def _panel_comparator(panel):
    run = panel.get("fullRun") or {}
    if "afHybrid" in run:
        if "hybrid" in run or (panel.get("shave") or {}).get("circuit") != "hybrid":
            raise ValueError("an AF hybrid requires a single matching comparator price")
        return run["afHybrid"]
    return run.get("hybrid")


def archive_comparator_of(priced: List[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """The archive index key of a request's priced panels (the site's `parsePublishRequest` rule): None when no full
    panel carries `fullRun.hybrid`; the comparator selection when the full board is the one `mapping.HYBRID_DELTA` panel
    and it does. A hybrid beside a plain full panel, a full panel at another delta, or two selections, is refused."""
    full = [p for p in priced if p.get("board") == "full"]
    blocks = [_panel_comparator(p.get("panel") or {}) for p in full]
    blocks = [b for b in blocks if b is not None]
    if not blocks:
        return None
    if len(blocks) != len(full) or [p.get("delta") for p in full] != [mapping.HYBRID_DELTA]:
        raise ValueError(HYBRID_FULL_PANEL_RULE)
    selection = blocks[0]["evidence"]["selection"]
    if any(b["evidence"]["selection"] != selection for b in blocks):
        raise ValueError("the full-run panels' hybrid prices were bound from different comparator selections")
    return json.loads(json.dumps(selection))


def check_archive_comparator(request: Dict[str, Any]) -> None:
    """A whole request's `archive.comparator` against its priced panels: present exactly when the full board is the one
    `mapping.HYBRID_DELTA` panel and it carries a hybrid, equal to its selection, and bound to the submission's policy.
    Raises `ValueError`."""
    key = request.get("archive", {}).get("comparator")
    derived = archive_comparator_of(request.get("priced", []))
    if derived is None:
        if key is not None:
            raise ValueError("the archive records a comparator selection that no priced panel carries")
        return
    if key is None:
        raise ValueError("a hybrid row needs its archive index key (archive.comparator)")
    if key != derived:
        raise ValueError("the archive index key is not the comparator selection the hybrid was priced with")
    digest = request.get("submission", {}).get("policyDigest")
    for p in request["priced"]:
        block = _panel_comparator(p.get("panel") or {})
        if block is not None and block["evidence"]["policyDigest"] != digest:
            raise ValueError("the hybrid evidence names a different policy than the submission")


#: The compiled selector of each full-board primitive (`PrimitiveSynthesis.attest _ .pp`).
FULL_PRIMITIVE_SELECTIONS = {
    "catalyticB2": {"schema": "forshor.primitive-selection/v1", "scope": "pp", "backend": "catalytic-b2"},
    "adaptiveB3": {"schema": "forshor.primitive-selection/v1", "scope": "pp", "backend": "adaptive-b3"}}


def full_primitive_of(compiled: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """The full-board primitive selector a readout-route export carries, or None: catalyticB2 (a fixed T, priced by
    `full_board_primitive`) or adaptiveB3 (an expected T, priced by `full_board_b3`); anything else by the overlay's own
    selector rule."""
    from . import full_board_b3 as fb3, full_board_primitive as fbp
    if not isinstance(compiled, dict) or fbp.PRIMITIVE_KEY not in compiled:
        return None
    selection = compiled[fbp.PRIMITIVE_KEY]
    if not fb3.is_b3(selection):
        fbp.primitive_of(selection)     # catalyticB2, or the selector rule's refusal
    # freeing:H6 begin
    from . import steps_compose
    return steps_compose.carry_rs_steps(json.loads(json.dumps(selection)), compiled)
    # freeing:H6 end


def without_full_primitive(compiled: Dict[str, Any]) -> Dict[str, Any]:
    """What the readout, design and comparator gates rule on beside a full-board primitive: the export without its key."""
    from . import full_board_primitive as fbp
    return {k: v for k, v in compiled.items() if k != fbp.PRIMITIVE_KEY} if fbp.PRIMITIVE_KEY in compiled else compiled


def archive_primitive_of(priced: List[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """The archive index key of a request's full-board primitive (`archive.primitive`): None when no full panel carries
    `fullRun.primitive`; its compiled selector when every one does with the same backend. Raises `ValueError`."""
    full = [(p.get("panel") or {}).get("fullRun") or {} for p in priced if p.get("board") == "full"]
    af = [(p["panel"].get("shave") or {}).get("primitive") for p in priced if p.get("board") == "full"]
    if any(af):
        selector = FULL_PRIMITIVE_SELECTIONS["catalyticB2"]
        if any(s != selector for s in af) or any("primitive" in f for f in full):
            raise ValueError("a full-board AF primitive must be bound on every full panel")
        return dict(selector)
    blocks = [f["primitive"] for f in full if "primitive" in f]
    if not blocks:
        return None
    if len(blocks) != len(full) or len({b["backend"] for b in blocks}) != 1:
        raise ValueError("a full-board primitive is priced on every full-run panel or on none, with one backend")
    name = blocks[0]["primitive"]
    return json.loads(json.dumps(FULL_PRIMITIVE_SELECTIONS[name]))


def leaf_of(compiled: Any) -> Optional[Dict[str, Any]]:
    """The PhaseProduct leaf a readout-route export prints (`phase_leaf.LEAF_KEY`, a rotations or cma leaf), as the
    compiled object, or None: no leaf, or the uniform leaf (the legacy `submitted_primitive` path). Refused by
    `phase_leaf`'s classes. Raises `ValueError`."""
    from . import phase_leaf
    # freeing:F2 begin
    from . import ptp_leaf_overlay
    if ptp_leaf_overlay.is_ptp_document(compiled) and phase_leaf.LEAF_KEY in compiled:
        try:
            ptp_leaf = ptp_leaf_overlay.leaf_of(compiled)           # `phase_leaf.parse_leaf` refuses a `forshor.ptp-*` leaf
        except phase_leaf.LeafRefused as error:
            raise ValueError(str(error)) from error
        return json.loads(json.dumps(ptp_leaf))
    # freeing:F2 end
    from . import signed_product_leaf      # freeing:SP (the same reader with the signed-product form added)
    leaf = signed_product_leaf.printed_leaf(compiled)
    return None if leaf is None else json.loads(json.dumps(compiled[phase_leaf.LEAF_KEY]))


def without_leaf(compiled: Any) -> Any:
    """The export without its leaf key (`phase_leaf.without_leaf`): the very object when it has none."""
    from . import phase_leaf
    return phase_leaf.without_leaf(compiled)


def leaf_label_of(priced: List[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """The declared PhaseProduct leaf a request's panels were priced with (the results contract's leaf label: form and
    method, or a cma leaf's maxError, maxLeafBits and rest): None when no panel carries a leaf block; the declaration
    when every PhaseProduct panel (`panel.leaf`) and every full panel (`fullRun.leaf`) carries one, all from the same
    declaration (their realised parameters may differ: each board prices its own circuit). The publisher writes it on
    the stored rows and keys a leaf variant by it; the request carries it on the panels only. Raises `ValueError`."""
    blocks = [((p.get("panel") or {}).get("fullRun") or {}).get("leaf") if p.get("board") == "full"
              else (p.get("panel") or {}).get("leaf") for p in priced]   # freeing:F2 (the ptp panels' leaf is read too)
    signed = [bool(((p.get("panel") or {}).get("shave") or {}).get("signedProductLeaf")) for p in priced]
    if any(signed):
        if any(blocks) or not all(signed):
            raise ValueError("the AF signed-product charge must be present on every priced board")
        from . import signed_product_leaf
        return {"form": signed_product_leaf.FORM}
    kicked = [((p.get("panel") or {}).get("shave") or {}).get("kickLeaf") for p in priced]
    if any(kicked):
        if any(blocks) or any(label != kicked[0] for label in kicked):
            raise ValueError("the AF leaf was not charged on every panel")
        return kicked[0]
    label = mapping.check_leaf_pairing(blocks)
    return None if label is None else json.loads(json.dumps(label))


def aqft_of(compiled: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """The approximate-QFT driver a readout-route export carries, checked by ForShor's rule names
    (`intake_v2.compiled_aqft`), or None. Raises `ValueError`."""
    from intake_v2 import Refused, compiled_aqft_composed as compiled_aqft  # freeing:C2
    try:
        driver = compiled_aqft(compiled)
    except Refused as error:
        raise ValueError(error.reason) from error
    return None if driver is None else json.loads(json.dumps(driver))


def archive_aqft_of(priced: List[Dict[str, Any]], hybrid_driver: Optional[Dict[str, Any]] = None) -> Optional[Dict[str, Any]]:
    """The archive index key of a request's driver (`archive.aqft`, the compiled `forshor.aqft-driver/v1` object). On the
    reference multiplication it is derived from the panels: every full panel carries `fullRun.aqft`, all priced from the
    same driver. On the hybrid the driver is the hybrid's cuts (the panels carry no `aqft` block) and the key is the
    declared driver, checked against `archive.comparator` by `check_archive_aqft`. Raises `ValueError`."""
    from .aqft_overlay import driver_of_block
    full = [(p.get("panel") or {}).get("fullRun") or {} for p in priced if p.get("board") == "full"]
    if any("aqft" in f and "afAqft" in f for f in full):
        raise ValueError("a full-board panel cannot price two approximate-QFT drivers")
    blocks = [f[key] for f in full for key in ("aqft", "afAqft") if key in f]
    if hybrid_driver is not None:
        if blocks:
            raise ValueError("a driver on the hybrid is priced as the hybrid's cuts, never as an aqft block")
        return json.loads(json.dumps(hybrid_driver))
    if not blocks:
        return None
    if len(blocks) != len(full):
        raise ValueError("an aqft driver is priced on every full-run panel or on none")
    def driver_key(block):
        if block.get("mode") != "shave-aqft-driver":
            return driver_of_block(block)
        # The AF record keeps the typed cutoff (`m` for classic, `t` otherwise).
        roles = []
        for role in block["roles"]:
            key = "m" if role["choice"] == "classic" else "t"
            roles.append({**role, "parameter": role[key]})
        return driver_of_block({"roles": roles})

    drivers = [driver_key(b) for b in blocks]
    if any(d != drivers[0] for d in drivers):
        raise ValueError("the full-run panels' aqft prices were priced from different drivers")
    return drivers[0]


def check_archive_aqft(request: Dict[str, Any]) -> None:
    """A whole request's `archive.aqft` against its priced panels (the site's rule): on the reference multiplication equal
    to every full panel's block; on the hybrid its cuts are inside `archive.comparator`'s approximate CT, slot for slot.
    Raises `ValueError`."""
    from .aqft_overlay import hybrid_cuts, parse_driver
    archive = request.get("archive", {})
    key = archive.get("aqft")
    comparator = archive.get("comparator")
    derived = archive_aqft_of(request.get("priced", []), key if comparator is not None else None)
    if derived != key:
        raise ValueError("the archive's aqft index key is not the driver the panels were priced with")
    if key is not None and comparator is not None:
        cuts = hybrid_cuts(parse_driver(key))
        held = comparator.get("approx_ct") or {}
        if any(held.get(slot) != cut for slot, cut in cuts.items()):
            raise ValueError("the hybrid's approximate CT does not carry the driver's cuts")


#: The one value of the archive's `adder` axis (`archive_policy.ADDER_SLICED`); the legacy price is the absence of the key.
SLICED_ADDER = "sliced"
#: The declaration the sliced-adder annotation names (`policy_source.SLICED_ADD_NAME`), and the argument `pricing.price_views`
#: and `pricing.full_hooks` take as `sliced=`: `{"declaration": "slicedAdd", "sourceSha256": <sha256 of the verified source>}`.
SLICED_DECLARATION = "slicedAdd"
_SHA256_HEX = re.compile(r"[0-9a-f]{64}")


def check_sliced_request(sliced: Any, *, policy, pair, hybrid, primitive, full_primitive, aqft, aqft_hybrid, fallback,
                         provider, leaf=None) -> None:
    """A bit-sliced adder is priced on a PhaseProduct band policy on the coherent run, the semiclassical readout, the QFT
    design and the composed design; beside anything else it is refused by name (`R:sliced-*`), never priced as something
    it is not. The intake refuses the same pairs from the source and the compiled export, earlier; this is the request's
    own guard. Raises `ValueError`."""
    if not (isinstance(sliced, dict) and set(sliced) == {"declaration", "sourceSha256"}
            and sliced["declaration"] == SLICED_DECLARATION and isinstance(sliced["sourceSha256"], str)
            and _SHA256_HEX.fullmatch(sliced["sourceSha256"])):
        raise ValueError(f"R:sliced-form: the sliced-adder declaration is {{\"declaration\": \"{SLICED_DECLARATION}\", "
                         f"\"sourceSha256\": <64 hex>}}, not {sliced!r}")
    if provider is not None:
        raise ValueError("R:sliced-tree: the bit-sliced adder is a PhaseProduct band-policy option, not a tree's")
    if policy.mode != pair:
        raise ValueError("R:sliced-ptp: the bit-sliced adder is a PhaseProduct option, not a PhaseTripleProduct policy's")
    for key, present, what in (("leaf", leaf is not None, "a PhaseProduct leaf"),
                               ("hybrid", hybrid is not None, "the HRS-PP-hybrid comparator"),
                               ("primitive", bool(primitive), "a standalone synthesis primitive"),
                               ("full-primitive", full_primitive is not None, "the full-board primitive"),
                               ("aqft", aqft is not None or aqft_hybrid is not None, "an approximate-QFT driver"),
                               ("synthesis", bool(fallback), "a synthesis method")):
        if present:
            raise ValueError(f"R:sliced-{key}: a sliced adder is not priced beside {what}")


def sliced_blocks(priced: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """The `slicedAdd` annotations of a request's priced panels, in order: `panel.fullRun.slicedAdd` on a full-board panel
    and `panel.slicedAdd` on a single-product board's, as the pricer places them (`pricing.price_views`)."""
    out = []
    for p in priced:
        panel = p.get("panel") or {}
        block = (panel.get("fullRun") or {}).get("slicedAdd") if p.get("board") == "full" else panel.get("slicedAdd")
        if block is not None:
            out.append(block)
    return out


def archive_adder_of(priced: List[Dict[str, Any]]) -> Optional[str]:
    """The archive index key of a request's adder style (`archive.adder`), derived from the priced panels so it cannot name
    a style no panel was priced with: None when no panel carries the annotation (the legacy price, no key), `SLICED_ADDER`
    when every panel does, all naming one declaration and one source. Raises `ValueError`."""
    blocks = sliced_blocks(priced)
    if not blocks:
        return None
    if len(blocks) != len(priced):
        raise ValueError("R:sliced-panels: the bit-sliced adder is priced on every panel of the request or on none")
    if any(not isinstance(b, dict) or b.get("declaration") != SLICED_DECLARATION
           or not isinstance(b.get("sourceSha256"), str) or not _SHA256_HEX.fullmatch(b["sourceSha256"]) for b in blocks):
        raise ValueError(f"R:sliced-form: a panel's sliced-adder annotation does not name `{SLICED_DECLARATION}` and a source sha256")
    if len({b["sourceSha256"] for b in blocks}) != 1:
        raise ValueError("R:sliced-source: the panels' sliced-adder annotations name different sources")
    return SLICED_ADDER


def check_archive_adder(request: Dict[str, Any]) -> None:
    """A whole request's `archive.adder` against its priced panels: present exactly when every panel carries the sliced-adder
    annotation, and equal to `SLICED_ADDER`; a request without the annotation carries no key. Raises `ValueError`."""
    key = request.get("archive", {}).get("adder")
    derived = archive_adder_of(request.get("priced", []))
    if derived is None:
        if key is not None:
            raise ValueError("the archive records an adder style that no priced panel carries")
        return
    if key is None:
        raise ValueError("a sliced-adder row needs its archive index key (archive.adder)")
    if key != derived:
        raise ValueError("the archive index key is not the adder style the panels were priced with")


# shave begin
#: The one value of the archive's `overflow` axis (`archive_policy.OVERFLOW_SHAVE`); the default (grow) is the absence of the key.
SHAVE_OVERFLOW = "shave"


def archive_overflow_of(priced: List[Dict[str, Any]]) -> Optional[Dict[str, str]]:
    """The archive keys of an ancilla-free request (`archive.overflow`, `archive.shaveCanonicalDigest`), derived from the priced
    panels' `shave` blocks so they cannot name a lowering no panel was priced with: None when no panel carries the block,
    else the mode and the one point program every panel names. Raises `ValueError`."""
    blocks = [(p.get("panel") or {}).get("shave") for p in priced]
    if not any(b is not None for b in blocks):
        return None
    if any(b is None for b in blocks):
        raise ValueError("R:shave-panels: the ancilla-free PhaseProduct is priced on every panel of the request or on none")
    if any(not isinstance(b, dict) or b.get("mode") != SHAVE_OVERFLOW or not isinstance(b.get("canonicalDigest"), str)
           or not _SHA256_HEX.fullmatch(b["canonicalDigest"]) for b in blocks):
        raise ValueError("R:shave-form: a panel's ancilla-free block does not name the mode and a point-program sha256")
    if len({b["canonicalDigest"] for b in blocks}) != 1:
        raise ValueError("R:shave-panels: the panels' ancilla-free blocks name different point programs")
    return {"overflow": SHAVE_OVERFLOW, "shaveCanonicalDigest": blocks[0]["canonicalDigest"]}


def _shave_design_of(selection):
    """The QFT families of an ancilla-free row's compiled full-run selection (after its synthesis methods are split off):
    the body's `qft` map, comparator included (`shave_provider.reference_design` validates it), or None. A profile, a
    non-reference multiplier or a phase-product step backend is refused by name (`R:shave-design`)."""
    from . import full_run_design as frd
    if selection is None:
        return None
    if isinstance(selection, dict) and selection.get("schema") == frd.SELECTION_SCHEMA \
            and str(selection.get(frd.PROFILE_KEY, "")).startswith("quotient-"):
        # COMPAT #12 (lane Q): a quotient-stream profile is the AF quotient-stream board (`shave_quotient`)
        from . import shave_quotient
        shave_quotient.check_profile(selection[frd.PROFILE_KEY])
        return {"quotient": selection[frd.PROFILE_KEY]}
    if not isinstance(selection, dict) or selection.get("schema") != frd.SELECTION_SCHEMA or frd.PROFILE_KEY in selection:
        raise ValueError("R:shave-design: an ancilla-free row takes a full-run design body of QFT families, not a profile "
                         f"({selection!r})")
    body = selection.get(frd.DESIGN_KEY)
    if not isinstance(body, dict) or set(body) - {"schema", frd.MULTIPLIER_KEY, frd.QFT_KEY, frd.PHASE_KEY} \
            or (body.get(frd.MULTIPLIER_KEY) or frd.MULTIPLIER_REFERENCE) != frd.MULTIPLIER_REFERENCE \
            or any(v != {"backend": "ross_selinger"} and not _catalytic_step(v)
                   for v in (body.get(frd.PHASE_KEY) or {}).values()):
        raise ValueError(f"R:shave-design: the ancilla-free row's design body is not QFT families on the reference "
                         f"multiplier ({body!r})")
    # K4: a catalytic phase-product step joins the families (the flat design `pricing` splits into its kick scopes)
    steps = {k: dict(v) for k, v in (body.get(frd.PHASE_KEY) or {}).items() if _catalytic_step(v)}
    return {**(body.get(frd.QFT_KEY) or {}), **steps} or None


def _catalytic_step(v) -> bool:
    """A compiled catalytic phase-product step (`full_run_design`: {backend: catalytic, max_error[, max_leaf_bits]})."""
    return isinstance(v, dict) and v.get("backend") == "catalytic" and set(v) in (
        {"backend", "max_error"}, {"backend", "max_error", "max_leaf_bits"})


def _shave_delta() -> str:
    from .shave_provider import SHAVE_DELTA
    return SHAVE_DELTA


def check_shave_request(provider, *, forshor, sliced, negation) -> None:
    """An ancilla-free request arrives canonicalised (BUILD_SCOPE §3.7: no sliced or scratch-negation declaration reaches the
    pricer) and with no grow-mode IR agreement: `forshor_record` compares two grow prices, which says nothing about the AF
    circuit (C §0.5), so the AF row carries the AF agreement (`shave_ir`) or none. Raises `ValueError`."""
    if getattr(provider, "route", None) != SHAVE_OVERFLOW:
        return
    if sliced is not None or negation is not None:
        raise ValueError("an ancilla-free row canonicalises the bit-sliced adder and the scratch negation before pricing")
    if forshor is not None and not (isinstance(forshor, dict) and forshor.get("route") == SHAVE_OVERFLOW):
        raise ValueError("R:shave-ir: an ancilla-free row is not bound by the grow-mode IR agreement; it carries the ancilla-free one")
# shave end


def build_primitive_request(policy_json: Dict[str, Any], *, compiled, verifier_pin, lean_source, preparation=None,
                            model, **request_args) -> Dict[str, Any]:
    """Local standalone-primitive qualification only: this entry point grants no publication authority, and the
    production publish path has no caller for it (`intake_v2.publish_verification` refuses a primitive outright).

    The compiled `submitted_primitive` selector is BOUND here -- by `primitive_overlay.bind_compiled_primitive`,
    against the document and the submitted source -- before anything is priced, so a selector bound to another policy,
    another board or another verifier prices nothing. The policy is then priced on its OWN single-product board alone:
    the full order-finding board takes no primitive, so a primitive request must not carry it (the overlay refuses the
    full board by name, and `price_views` hooks the overlay into the single-product branch only; without this the full
    row would be published as if the standalone option had been honoured).

    `preparation` is the attested catalyst words KEYED BY DELTA (`{"1e-2": {...}, ...}`), or None for a primitive that
    prepares no catalyst. It is per-delta because the uniform catalyst width b is a function of delta
    (`primitive_overlay.uniform_b`: the per-site rounding over every site must fit half the rotation pool), so one
    bank cannot serve four precisions -- the recorded qualification ledger attests one bank per delta for exactly this
    reason. A delta with no attested bank is not quietly priced at the default: the overlay refuses, because
    catalyticB2 with `preparation=None` fails its "one word per resolution 4..b" check. adaptiveB3 measures and resets,
    so it attests none at any delta and is refused if offered one."""
    from intake_v2 import check_legacy_full_run_source, require_primitive_epoch
    from policy_options import check_no_full_run_export
    from .primitive_overlay import bind_compiled_primitive

    check_legacy_full_run_source(lean_source.decode("utf-8"))
    check_no_full_run_export(compiled)
    # An engine at another epoch cannot rule on a primitive submission at all. That is an OPERATOR-side stop
    # (`Incomplete` at stage `epoch`, as for the readout) and not a verdict on the policy, and it is checked here --
    # before the binding, whose own epoch `ValueError` would surface as a refusal of the participant's file.
    require_primitive_epoch(model)
    eng = engine.load()
    policy = eng.tables.Policy.from_json(policy_json)
    selection = compiled["submitted_primitive"]
    primitive = bind_compiled_primitive(policy, compiled, verifier_pin=verifier_pin, lean_source=lean_source)
    return _build_request(policy_json, model=model, primitive=selection, preparation=preparation,
                          primitive_evidence=primitive, **request_args)


def build_coherent_variant_request(policy_json: Dict[str, Any], *, model, primitive_from, **request_args) -> Dict[str, Any]:
    """Local inverse-order rehearsal: add coherent full pricing without replacing the primitive."""
    from .readout_overlay import EPOCH

    if policy_json.get("mode") != engine.load().tables.PAIR or epoch_of(model) != EPOCH or primitive_from is None:
        raise ValueError("a coherent variant requires PhaseProduct and a prior primitive in the current epoch")
    return _build_request(policy_json, model=model, primitive_from=primitive_from, **request_args)


def rehearse_qualified_request(receipt, *, source: bytes, compiled_sha256, index, published_ids, model,
                               head_sha, github_login, store, **request_args) -> Dict[str, Any]:
    """Bind a local qualification receipt to independently supplied source and ledger data.

    No publication authority is granted here. Hosted intake must obtain those
    inputs from the trusted GitHub run and publisher, not from this receipt.
    """
    from archive_policy import plan_readout_variant
    from intake_v2 import (VERIFICATION_SCHEMA, Refused, check_full_run_binding, check_legacy_full_run_source,
                           forshor_record, policy_from_document, require_coherent_export)
    from policy_options import check_measured_full_run_export, check_no_full_run_export
    from .readout_qft_overlay import design_of_measured
    from .readout_overlay import EPOCH, VERIFIER_PIN, bind_compiled_readout

    if (not isinstance(receipt, dict) or not isinstance(source, bytes)
            or receipt.get("schema") != VERIFICATION_SCHEMA or receipt.get("login") != github_login
            or receipt.get("leanSha256") != sha256(source).hexdigest()
            or receipt.get("leanSource") != source.decode("utf-8")):
        raise ValueError("qualification receipt does not match the trusted author or source")
    check_legacy_full_run_source(source.decode("utf-8"))
    qualification = receipt.get("localReadoutQualification")
    document = receipt.get("printed")
    if not isinstance(qualification, dict) or not isinstance(document, dict):
        raise ValueError("missing local readout qualification or its compiled export")
    if qualification.get("mode") == "semiclassical":
        # The measured route admits a bound reference-topology design, as `build_measured_request` does.
        check_measured_full_run_export(document)
        try:
            check_full_run_binding(source.decode("utf-8"), document)
        except Refused as error:
            raise ValueError(error.reason) from error
        from .fallback_overlay import split_rotations
        from . import kick_overlay      # freeing:H3
        design_of_measured(split_rotations(kick_overlay.split_kicks(full_run_design.selection_of(document))[0])[0])      # freeing:H3
    else:
        check_no_full_run_export(document)
    if model != epoch.model_of() or receipt.get("model") != model or epoch_of(model) != EPOCH:
        raise ValueError("qualification receipt was made for a different model")
    if sha256_hex(document) != compiled_sha256:
        raise ValueError("qualification receipt differs from the separately recorded compiled export")
    mode = qualification.get("mode")
    if mode not in ("coherent", "semiclassical") or document.get("submitted_readout") != mode:
        raise ValueError("readout qualification does not match the compiled selection")
    eng = engine.load()
    raw_policy = receipt.get("policy")
    if not isinstance(raw_policy, dict):
        raise ValueError("qualification receipt lacks a policy")
    policy = eng.tables.Policy.from_json(raw_policy)
    policy_json = policy.to_json()
    digest = policy_digest(policy_json)
    if (policy.mode != eng.tables.PAIR or receipt.get("digest") != digest
            or policy_digest(policy_from_document(eng, document).to_json()) != digest):
        raise ValueError("qualification receipt and compiled export disagree on the policy")
    envelope = receipt.get("envelope")
    if not isinstance(envelope, dict):
        raise ValueError("qualification receipt lacks this attempt's mirror envelope")
    current_mirror, _ = stomirror_from_envelope(envelope, policy_json, model, "pp")
    stored_mirror, _ = store.stomirror(policy_json, model, "pp")
    if current_mirror is None or current_mirror != stored_mirror:
        raise ValueError("qualification receipt's mirror does not match the accepted mirror record")
    readout = None
    if mode == "semiclassical":
        readout = bind_compiled_readout(policy, document, verifier_pin=VERIFIER_PIN, lean_source=source)
        if qualification.get("evidence") != readout:
            raise ValueError("qualified readout evidence does not match the compiled export")
    else:
        if document.get("schema") != "forshor.policy-submission/v1" or qualification.get("evidence") is not None:
            raise ValueError("coherent qualification must not carry measured evidence")
        require_coherent_export(document)
        if receipt.get("forshor") != forshor_record(eng, policy, document, VERIFIER_PIN):
            raise ValueError("coherent qualification does not bind the operational verifier pin")
    primitive_from = plan_readout_variant(index, digest=digest, login=github_login, head_sha=head_sha,
                                         readout=mode, published_ids=published_ids)
    return _build_request(policy_json, model=model, head_sha=head_sha, github_login=github_login, store=store,
                          readout=readout, full_run=full_run_design.selection_of(document),
                          primitive_from=primitive_from, **request_args)


def _build_request(policy_json, *, model, store, head_sha, pull_number, github_login, run_id, submitted_at, evaluated_at,
                   archive_commit, accepted_ids, evaluation_key, base_generation, number, forshor=None,
                   readout=None, full_run=None, primitive_from=None, primitive=None, preparation=None,
                   primitive_evidence=None, hybrid=None, full_primitive=None, fallback=None,
                   pp_preparation=None, aqft=None, aqft_hybrid=None, provider=None, leaf=None, sliced=None,
                   board_q=False,   # freeing:F3 (a published PhaseTripleProduct B2 row: board Q + the catalyst's slots)
                   log=lambda s: None, negation=None,      # freeing:I1
                   af_uniform_leaf=False, requested_boards=None):      # freeing:I1
    # First, before any evidence lookup or any pricing: a compiled selection this pipeline cannot convert is
    # reported, never priced as the default, and no part of a request is built for it. A selection that DOES
    # convert is threaded to the pricing loop below, at `mapping.DESIGN_DELTA` and nowhere else: the QFT design
    # surface is qualified at that one precision, and the other three deltas of a publish request are the
    # design-free panels of the same policy that they already are -- the same policy at a different precision,
    # which is what every panel ever published is. They are priced with no `design` keyword at all, the exact
    # call 792464f made, so their bytes cannot move. Refusing the whole request instead (which is what a design
    # at every delta did) meant a design-bearing document could never complete one.
    # A rotation-fallback selection's rotations are split off first and priced as the expected price at
    # `mapping.DESIGN_DELTA`, like any full-run design; a selection without them is returned by the split as it is.
    from .fallback_overlay import split_rotations
    # Beside a declared leaf an explicit Ross-Selinger step or family field is an override the leaf must see.
    leaf_rotations = None
    cut_kick = getattr(provider, "route", None) == SHAVE_OVERFLOW and getattr(provider, "cut_selection", None) is not None
    quotient_profile = (getattr(provider, "route", None) == SHAVE_OVERFLOW and isinstance(full_run, dict)
                        and str(full_run.get("profile", "")).startswith("quotient-"))
    if leaf is not None and not cut_kick and not quotient_profile:
        from .full_leaf_overlay import leaf_scopes
        # freeing:G3 begin
        if readout is None and hybrid is None:
            from .coherent_leaf_overlay import leaf_scopes       # the coherent run also takes `exponent` as a site
        # freeing:G3 end
        leaf_rotations = leaf_scopes(full_run)
    # freeing:G2 begin
    if readout is None and (hybrid is None or getattr(hybrid, "readout", None) == "coherent"):
        from .coherent_synthesis import split_rotations          # the coherent run also takes `exponent` as a site
    # freeing:G2 end
    # freeing:H3 begin -- a selective kick is set aside before the synthesis methods, and priced beside the measured readout alone
    from . import kick_overlay
    full_run, kick = kick_overlay.split_kicks(full_run)
    if kick:
        kick_overlay.check_beside(sliced=sliced, leaf=leaf, full_primitive=full_primitive, hybrid=hybrid, aqft=aqft,
                                  fallback=fallback, design=None, measured=bool(readout))
        if primitive or aqft_hybrid is not None or pp_preparation is not None:
            raise ValueError("R:kick-design: a selective kick is priced on the full board of its own run, beside no primitive")
    # freeing:H3 end
    if cut_kick:
        from . import shave_cut_design
        full_run, rotations = shave_cut_design.split_run(full_run, coherent=not readout)
    else:
        full_run, rotations = split_rotations(full_run)
    if rotations and fallback:
        raise ValueError("a rotation-fallback selection is passed once, in the selection or beside the hybrid")
    fallback = fallback or leaf_rotations or rotations or None
    design = (_shave_design_of(full_run) if getattr(provider, "route", None) == SHAVE_OVERFLOW         # shave (A4)
              else full_run_design.design_of(full_run))
    if kick and (design or fallback):      # freeing:H3
        raise ValueError(f"{kick_overlay.CLASS}-{'method' if fallback else 'design'}: a selective kick is priced beside no QFT design "
                         "and no synthesis method")
    eng = engine.load()
    policy = eng.tables.Policy.from_json(policy_json)
    check_shave_request(provider, forshor=forshor, sliced=sliced, negation=negation)      # shave
    if getattr(provider, "route", None) == SHAVE_OVERFLOW:                                 # shave
        from .shave_provider import reference_design                                      # shave (COMPAT A4)
        from .shave_kick_scoped import kick_design_of                                      # shave (K4)
        _kick, _rest = kick_design_of(design if not (isinstance(design, dict) and set(design) == {"quotient"}) else None)
        design = design if cut_kick or (isinstance(design, dict) and set(design) == {"quotient"}) or _kick \
            or reference_design(_rest) else None                                            # shave (A4; #12 quotient; K4)
    if sliced is not None:
        # freeing:D1 begin
        from . import sliced_v2
        sliced_v2.check_sliced_request(sliced, policy=policy, pair=eng.tables.PAIR, hybrid=hybrid, primitive=primitive,
                                       full_primitive=full_primitive, aqft=aqft, aqft_hybrid=aqft_hybrid, fallback=fallback,
                                       provider=provider, leaf=leaf)
        # freeing:D1 end
    if primitive_from is not None and (not isinstance(primitive_from, str) or not re.fullmatch(r"[0-9a-f]{40}", primitive_from)
                                        or primitive_from == head_sha or primitive_from not in accepted_ids):
        raise ValueError("a full-only variant needs a different accepted primitive entry")
    if primitive and primitive_from:
        raise ValueError("a standalone primitive and a full-only variant of a prior entry are different submissions")
    if hybrid is not None and (primitive or (design and getattr(provider, "route", None) != SHAVE_OVERFLOW)):   # shave: A4
        raise ValueError("the HRS-PP-hybrid comparator carries its own design; no reference design or standalone "
                         "primitive is priced beside it")
    # freeing:b2-lift -- catalyticB2 beside a design is a full-only variant of the PhaseProduct entry that holds the same
    # primitive (`archive_policy.check_pp_input` compares them); its price is composed from this file alone
    if full_primitive is not None and (primitive or (primitive_from and full_primitive.get("backend") != "catalytic-b2")):
        raise ValueError("a full-board primitive is not a standalone primitive or a full-only variant of a prior entry")
    # A full-run submission that declares catalyticB2 is priced with it on the PhaseProduct board too, from the
    # catalyst preparation words made on its own route (`b2_preparation`), at every delta.
    pp_primitive = None
    if pp_preparation is not None:
        if full_primitive is None or full_primitive.get("backend") != "catalytic-b2":
            raise ValueError("catalyst preparation words reprice the PhaseProduct row of a catalyticB2 submission only")
        if sorted(pp_preparation) != sorted(mapping.DELTA_KEYS):
            raise ValueError("the PhaseProduct row needs its catalyst preparation at every delta")
        pp_primitive = full_primitive
    elif (full_primitive is not None and full_primitive.get("backend") == "catalytic-b2"
          and getattr(provider, "route", None) != SHAVE_OVERFLOW):
        raise ValueError("a catalyticB2 full-run submission reprices its PhaseProduct row: its catalyst "
                         "preparation words are required")
    elif (full_primitive is not None and full_primitive.get("backend") == "adaptive-b3"
          and getattr(provider, "route", None) != SHAVE_OVERFLOW):
        # The same declaration selects the probe for the PhaseProduct row (`adaptive_b3_overlay`); it keeps no resident
        # catalyst, so it needs no preparation words.
        pp_primitive = full_primitive
    # freeing:C4 begin
    # freeing:C5 begin
    if aqft is not None and (hybrid is not None or primitive or (full_primitive is not None and full_primitive.get("backend")
                                                                  not in ("catalytic-b2", "adaptive-b3"))):
        raise ValueError("an aqft driver on the reference multiplication is priced without a hybrid, a primitive (standalone or "
                         "full-board) or a fallback (on the "
                         "hybrid it is the hybrid's cuts); beside a full-run QFT design both are priced in its block")
    # freeing:C5 end
    # freeing:C4 end
    # A declared PhaseProduct leaf (the compiled `forshor.phase-leaf/v1` object) is priced on the PhaseProduct and the full
    # panel at `mapping.DESIGN_DELTA`, the submission's only rows. The uniform leaf is the catalyticB2 primitive and never arrives here.
    leaf_decl = None
    if leaf is not None:
        from . import phase_leaf
        from . import signed_product_leaf      # freeing:SP
        leaf_decl = signed_product_leaf.leaf_of_selection(leaf)
        if primitive or full_primitive is not None or pp_preparation is not None:
            raise ValueError("R:leaf-twice: a PhaseProduct leaf is not priced beside a synthesis primitive")
        # freeing:C4 begin
        if aqft is not None and leaf_decl.form != "rotations":      # (the signed-product leaf is refused here too)
            raise ValueError("R:leaf-aqft: a PhaseProduct leaf is not priced beside an approximate-QFT driver on the "
                             "reference multiplication")
        # freeing:C4 end
    if aqft_hybrid is not None and hybrid is None:
        raise ValueError("a hybrid's aqft key needs the hybrid")
    # freeing:C1 begin -- the driver on the hybrid is its cuts, and the full-board primitive is priced on them
    if aqft_hybrid is not None and primitive:
    # freeing:C1 end
        # ForShor's `Shor.OptIn.aqftExclusive` refuses a driver beside a non-default primitive on either multiplication.
        raise ValueError("R:exclusive: an aqft driver on the hybrid is not priced beside a primitive (standalone or "
                         "full-board)")
    boards = ["full"] if primitive_from else boards_for(policy.mode)
    if primitive:
        # The standalone board alone. `boards_for` adds `full` for a PhaseProduct policy, and the full order-finding
        # board takes no primitive at all, so including it would publish the plain coherent run beside a standalone
        # price -- announcing the default as if the option had been honoured on the whole run.
        boards = ["pp" if policy.mode == eng.tables.PAIR else "ptp"]
    # freeing:I1 begin
    # The scratch negation (`negation_overlay`): the policy's single-product board only, beside no other option. The tree's own
    # declaration (`raw.scratch_negation`) and the request's agree, or nothing is priced. The board set of a scratch request is that
    # one board unless the caller names its boards; a request that names the full order-finding board (a full-only variant, or a
    # `requested_boards` that lists it) is refused by `R:negation-full`, never narrowed to the other board.
    if requested_boards is not None and negation is None:
        raise ValueError("a board set is named for the scratch negation only")
    tree_scratch = provider is not None and bool(getattr(provider, "raw", {}).get("scratch_negation"))
    if (negation is not None) != tree_scratch and provider is not None:
        raise ValueError("R:negation-unpriced: a tree that names the scratch negation is priced with its declaration, and only then")
    if negation is not None:
        from . import negation_overlay
        single = "pp" if policy.mode == eng.tables.PAIR else "ptp"
        if requested_boards is not None:
            boards = list(requested_boards)
        elif not primitive_from:
            boards = [single]
        negation_overlay.check_request(negation, boards=boards, readout=bool(readout), hybrid=hybrid,
                                       aqft=aqft if aqft is not None else aqft_hybrid, primitive=primitive,
                                       full_primitive=full_primitive, fallback=fallback, design=design, leaf=leaf, sliced=sliced)
        if boards != [single]:
            raise ValueError(f"the scratch negation is priced on the {single} board alone ({boards} requested)")
    # freeing:I1 end
    mirror_board = "ptp" if "ptp" in boards else "pp"
    mirror, why = store.stomirror(policy_json, model, mirror_board)
    if mirror is None:
        raise ValueError(f"not publishable: no valid STO mirror evidence for this policy ({why})")
    verification = {"stoMirror": mirror, "forshorPolicy": forshor if mirror_board == "pp" else None}
    if readout:
        if forshor is not None:
            raise ValueError("measured proof must not claim coherent IR agreement")
        verification["readout"] = readout
    if primitive_evidence is not None:
        if forshor is not None or readout:
            raise ValueError("a standalone primitive proof claims no coherent IR agreement and no measured readout")
        verification["primitive"] = primitive_evidence
    epoch = epoch_of(model)
    pr_url = f"https://github.com/{SUBMISSIONS_REPO}/pull/{pull_number}"
    priced = []
    for delta in mapping.DELTA_KEYS:
        # A declared rotations or cma leaf is priced and published at `mapping.DESIGN_DELTA` only, on both boards; its
        # rows are absent at the other three deltas, with no substitute price.
        if leaf_decl is not None and delta != mapping.DESIGN_DELTA:
            continue
        # An ancilla-free row is priced and published at delta 1e-2 only (`shave_provider.SHAVE_DELTA`, COMPAT A7)
        if getattr(provider, "route", None) == SHAVE_OVERFLOW and delta != _shave_delta():           # shave
            continue
        # A hybrid's full-board row exists at `mapping.HYBRID_DELTA` only; at the other three deltas only its other
        # boards are priced, with none of the full board's keywords. Without a hybrid every delta prices every board.
        on = boards if hybrid is None or delta == mapping.HYBRID_DELTA else [b for b in boards if b != "full"]
        if not on:
            continue
        full_here = "full" in on
        priced_leaf = leaf_decl
        if af_uniform_leaf:
            from . import phase_leaf
            if leaf_decl or not full_primitive or full_primitive.get("backend") != "catalytic-b2" or not aqft:
                raise ValueError("inconsistent AF uniform driver selection")
            priced_leaf = phase_leaf.Leaf("uniform")
        views = pricing.price_views(policy if provider is None else provider, f"Submission {head_sha[:12]}", delta, on,
                                    **({"measured": True} if readout else {}),
                                    **({"design": design} if design and delta == mapping.DESIGN_DELTA else {}),
                                    **({"fallback": fallback} if fallback and delta == mapping.DESIGN_DELTA else {}),
                                    # Unlike the QFT design, the standalone primitive is qualified at every delta the
                                    # boards publish, so it is passed to all four -- but with THIS delta's own
                                    # attested catalyst bank, because the uniform catalyst width moves with delta.
                                    # With no primitive no keyword is passed at all -- the exact call 792464f made --
                                    # so a default request's bytes cannot move.
                                    **({"primitive": primitive,
                                        "preparation": (preparation or {}).get(delta)} if primitive else {}),
                                    **({"board_q": True} if board_q and primitive else {}),   # freeing:F3
                                    # The hybrid comparator is priced on the full board at `mapping.HYBRID_DELTA` only
                                    # (the loop above leaves the full board out elsewhere). Without one no keyword is
                                    # passed, as for the primitive.
                                    **({"hybrid": hybrid} if hybrid is not None and full_here else {}),
                                    # The full-board primitive is priced on the full board only, at every delta the full
                                    # board is priced at, composed with the readout, the design (at DESIGN_DELTA) or the
                                    # hybrid of the same call. Without one no keyword is passed.
                                    **({"full_primitive": full_primitive} if full_primitive is not None and full_here and not af_uniform_leaf
                                       else {}),
                                    **({"primitive": pp_primitive, "preparation": (pp_preparation or {}).get(delta)}
                                       if pp_primitive is not None else {}),
                                       **({"aqft": aqft} if aqft is not None else {}),
                                    # The selective kick on the full board at `mapping.DESIGN_DELTA` only; without one no keyword.
                                    **({"kick": kick} if kick and full_here and delta == mapping.DESIGN_DELTA else {}),      # freeing:H3
                                    # The PhaseProduct leaf on every board at every delta; without one no keyword.
                                    **({"leaf": priced_leaf} if priced_leaf is not None else {}),
                                    # The bit-sliced adder is priced on every board and delta the request prices, composed
                                    # with whichever of the readout and the design the same call carries. Without one no
                                    # keyword is passed, as for every option above.
                                    **({"sliced": sliced} if sliced is not None else {}),
                                    # The scratch negation is priced on every board and delta the request prices (the policy's own
                                    # single-product board); without one no keyword is passed.
                                    **({"negation": negation} if negation is not None else {}))      # freeing:I1
        if readout and getattr(provider, "route", None) != SHAVE_OVERFLOW and "readoutQft" in views.get("full", {}).get("full", {}):
            from .readout_pins import current_pair, is_recorded
            rules = views["full"]["full"]["readoutQft"]["componentRules"]
            if is_recorded(readout):
                # Stored evidence recorded under an earlier pin: the composed price names the readout rule
                # the evidence was bound under, as the panel published before the move did. The rule's bytes differ
                # from that one only in the pin literal (`readout_pins`, condition 4).
                if rules["readout"] != current_pair()[1]:
                    raise ValueError("the composed readout rule is not the current readout rule")
                rules["readout"] = readout["ruleSha256"]
                # It also keeps the design rule labels it was published under (`readout_pins.as_recorded_design`).
                from .readout_pins import as_recorded_design
                views = as_recorded_design(views, readout["verifierPin"])
        for board in on:
            log(f"priced {board} {delta}")
            detail = mapping.panel_path(epoch, head_sha, board, delta)
            panel = (mapping.panel_of if provider is None else provider.panel)(
                views[board], epoch=epoch, row_id=head_sha, board=board, delta=delta, verification=verification)
            row = mapping.row_of(panel, origin="submission", name=f"{github_login}_sub{number}", created_at=submitted_at, pull_request_url=pr_url,
                                 submission_id=head_sha, detail=detail)
            # The site's existing `hybrid` record describes grow-mode transforms and workspace.
            # The AF census carries its own IR check and live windows, with a distinct wire type.
            if (panel.get("shave") or {}).get("circuit") == "hybrid":
                panel["fullRun"]["afHybrid"] = panel["fullRun"].pop("hybrid")
            if board == "full" and panel.get("shave") and panel["shave"].get("qftBand"):
                run = panel["fullRun"]
                key = "readoutQft" if run.get("readout") else "qft"
                if key in run:
                    run["afBand"] = run.pop(key)
            if board == "ptp" and panel.get("shave") and "primitive" in panel:
                block = panel.pop("primitive")
                if block["mode"] != "shave-kick-ptp" or block["backend"] != "catalytic-b2":
                    raise ValueError("R:shave-primitive: unsupported triple-product primitive")
                panel["shave"]["kickPrice"] = block["kick"]
            if board in ("pp", "full") and panel.get("shave"):
                run = panel.get("fullRun") or {}
                kicks = run.get("afKick") or panel.get("afKick") or (run.get("quotient") or {}).get("kick") or {}
                if full_primitive is not None or (leaf_decl is not None and leaf_decl.form == "cma"):
                    if not (kicks.get("steps") or kicks.get("printed", {}).get("verified")):
                        raise ValueError("R:shave-binding: the declared kick is not bound on the priced board")
                    if full_primitive is not None:
                        panel["shave"]["primitive"] = dict(full_primitive)
                    else:
                        panel["shave"]["kickLeaf"] = leaf_decl.label()
            priced.append({"board": board, "delta": delta, "row": row, "panel": panel})
    # The archive index key (DEVELOPING section 5: which design produced a row, recorded on the panel and as an index
    # key), derived from the panels themselves, so it cannot name a selection no panel was priced with. A request
    # without a hybrid has none, and its archive block is the one every request has always carried.
    comparator = archive_comparator_of(priced)
    if (comparator is None) != (hybrid is None):
        raise ValueError("the HRS-PP-hybrid comparator was not priced on the full board")
    full_selection = archive_primitive_of(priced)
    if (full_selection is None) != (full_primitive is None) or (full_primitive is not None and full_selection != full_primitive):
        raise ValueError("the full-board primitive was not priced on every full panel")
    aqft_key = archive_aqft_of(priced, aqft_hybrid)
    if (aqft_key is None) != (aqft is None and aqft_hybrid is None):
        raise ValueError("the aqft driver was not priced on the full board")
    # The leaf is on every PhaseProduct and full panel, from this declaration; the request carries it there and nowhere
    # else (the publisher labels the stored rows with it).
    if leaf_label_of(priced) != (None if leaf_decl is None else leaf_decl.label()):
        raise ValueError("the PhaseProduct leaf was not priced on every panel")
    adder = archive_adder_of(priced)
    if (adder is None) != (sliced is None):
        raise ValueError("R:sliced-unpriced: the bit-sliced adder was not priced on every panel of the request")
    if sliced is not None and any(b["sourceSha256"] != sliced["sourceSha256"] for b in sliced_blocks(priced)):
        raise ValueError("R:sliced-source: a panel's sliced-adder annotation names another source than the declaration")
    # freeing:I1 begin
    from . import negation_overlay as _negation_overlay
    negation_key = _negation_overlay.archive_negation_of(priced)
    if (negation_key is None) != (negation is None):
        raise ValueError("R:negation-unpriced: the scratch negation was not priced on every panel of the request")
    if negation is not None and any(b["sourceSha256"] != negation["sourceSha256"] for b in _negation_overlay.blocks(priced)):
        raise ValueError("R:negation-source: a panel's scratch-negation annotation names another source than the declaration")
    # freeing:I1 end
    overflow_keys = archive_overflow_of(priced)                                            # shave
    if (overflow_keys is None) != (getattr(provider, "route", None) != SHAVE_OVERFLOW):
        raise ValueError("R:shave-panels: the ancilla-free PhaseProduct was not priced on every panel of the request")
    request = {
        "schema": "forshor.publish/v2", "evaluationKey": evaluation_key, "baseGeneration": base_generation,
        "evaluation": {"repository": SUBMISSIONS_REPO, "headSha": head_sha, "archiveCommit": archive_commit, "runId": run_id,
                       "githubLogin": github_login, "pullRequestUrl": pr_url, "evaluatedAt": evaluated_at, "submittedAt": submitted_at},
        "archive": {"policyId": head_sha, "runId": run_id, "pullRequestNumber": str(pull_number), "acceptedIds": accepted_ids,
                    **({"comparator": comparator} if comparator is not None else {}),
                    **({"primitive": full_selection} if full_selection is not None else {}),
                    **({"aqft": aqft_key} if aqft_key is not None else {}),
                    **({"adder": adder} if adder is not None else {}),
                    **({"negation": negation_key} if negation_key is not None else {}),      # freeing:I1
                    **(overflow_keys or {})},                                                 # shave
        "model": model,
        "submission": {"id": head_sha, "pullRequestUrl": pr_url, "submittedAt": submitted_at,
                       "contributors": [{"githubLogin": github_login, "role": "submitter", "evidenceUrl": pr_url}],
                       "policyDigest": policy_digest(policy_json), "boards": boards, "verification": verification,
                       **({"primitiveFrom": primitive_from} if primitive_from else {})},
        "priced": priced,
    }
    if hybrid is not None:
        check_archive_comparator(request)
    if aqft_key is not None:
        check_archive_aqft(request)
    if adder is not None:
        check_archive_adder(request)
    if negation_key is not None:                                                           # freeing:I1
        _negation_overlay.check_archive_negation(request)                                  # freeing:I1
    return request

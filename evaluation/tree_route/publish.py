"""Publish a tree submission: `intake_v2.publish_verification` publishes a tree's verification record as it publishes a band
policy's, with the tree's PhaseProduct provider (`export_v2.pp_provider.TreeProvider`) where a policy's own is: the same
gates, bindings, request builders and archive axes, one row per board and delta, ranked on T, Q and Q x T with every other
row. What differs is where the numbers come from (`export_v2.tree_view`, the tree's own recursion on the engine's
primitives) and the panel's `tree`, which the site draws instead of the band ladder.

Nothing in the record is trusted. Before anything is priced this module re-checks it (`check_record`): the printed raw is
the digest's; the Python mirror and the board rules hold; the bands carry accepted policy-check evidence for this
epoch's model (`verification.stoMirror`, the evidence every submission row carries); and the PhaseProduct board's Q,
which the row presents as kernel-checked, is the one the record's proof module states. A record that claims a proved Q
without its proof module, or whose module states another number, is refused by name.

Qubits: on the PhaseProduct board the ranked Q is 2n + e, kernel-checked for the submission (`TreePolicyQubits`). On the
full board the kernel proves the plain balanced reference circuit's peak (`TreePolicyFullQubits`), so a tree that prices
that circuit is labelled kernel-checked (`tree_view.FULL_QUBITS_LABEL`) and its panel names the module; a tree that prices a
design (readout, QFT design, catalytic steps, hybrid, driver, catalyticB2, a synthesis method) prices another circuit, and
its Q is labelled as a band policy's is, evaluated, with no proof named (`mapping.reference_circuit_priced`).
"""
from __future__ import annotations

import hashlib
from typing import Any, Dict

from . import VERIFICATION_SCHEMA, board as boards, lean_modules, mirror
from .verify import check_axioms, digest_of

N = 2048
BOARDS = ("pp", "full")
PROOF_REFUSAL = "a tree's PhaseProduct-board Q is ranked as kernel-checked only with its proof module"
WIDTHS_REFUSAL = "a tree is priced at the widths the kernel proved for its calls, and this record has no such proof"
FULL_PROOF_REFUSAL = ("a tree's full-board Q is ranked as kernel-checked only with the module that proves it for the "
                      "plain balanced reference circuit, and only when the board prices that circuit")


class TreeRefused(ValueError):
    def __init__(self, stage: str, detail: str):
        super().__init__(f"{stage}: {detail}")
        self.stage, self.detail = stage, detail


def policy_json_of(raw: dict) -> Dict[str, Any]:
    """The bands of a tree as a policy document (the policy check's input; `intake_v2.normalise`d)."""
    from export_v2 import tree_overlay
    from intake_v2 import normalise
    return normalise(tree_overlay.policy_of(raw).to_json())


def full_qubits_text(full: Any, extra: int):
    """The one Lean text a record's `fullQubitsProof` may carry, or `None` when its `roots` are not a valid table. The record says
    which text: no `roots` key, the text generated before the root table (records verified earlier stay publishable); a `roots` key,
    the text those roots generate, the roots being a JSON list of sorted, distinct pairs of naturals. A record never chooses between
    the two texts by its source alone, and a record with the earlier text may not carry roots."""
    if not isinstance(full, dict):
        return None
    if "roots" not in full:
        return lean_modules.full_qubits_source(extra, legacy=True)
    roots = full["roots"]
    if not isinstance(roots, list) or not all(isinstance(pair, list) for pair in roots):
        return None
    try:
        return lean_modules.full_qubits_source(extra, roots)
    except ValueError:
        return None


def check_record(v: Dict[str, Any], *, model: Dict[str, Any], store) -> Dict[str, Any]:
    """Re-derive what a tree's verification record claims, or raise `TreeRefused`. Returns
    `{"raw", "policy", "mirror", "proof"}`: the printed submission, the bands' policy document, their policy-check evidence
    and the PhaseProduct board's proof record."""
    from export_v2 import tree_overlay

    def need(condition, stage, detail):
        if not condition:
            raise TreeRefused(stage, detail)

    need(isinstance(v, dict) and v.get("schema") == VERIFICATION_SCHEMA and v.get("route") == "tree", "format",
         "not a tree verification record")
    need(v.get("status") == "success", "format", f"the record's verdict is {v.get('status')!r}, not success")
    need(v.get("board") == "pp", "format", "a tree is published from its PhaseProduct-board record, which carries the "
                                           "kernel-checked qubit count")
    printed = v.get("printed")
    need(isinstance(printed, dict) and isinstance(printed.get("raw"), dict), "format", "the record has no printed tree")
    raw = printed["raw"]
    need(digest_of(raw) == v.get("digest"), "format", "the record's printed tree does not match its digest")
    checked = mirror.check_raw(raw)
    need(checked["admissible"], "mirror", f"the Python mirror refuses the printed tree: {checked.get('problems')}")
    try:
        boards.check(raw, "pp")
    except boards.BoardRefused as refusal:
        raise TreeRefused("board", str(refusal)) from None
    policy = policy_json_of(raw)
    need(v.get("policy") == policy, "format", "the record's bands are not the printed tree's")
    evidence, why = store.stomirror(policy, model, "pp")
    need(evidence is not None, "mirror", f"the bands carry no accepted policy-check evidence for this epoch: {why}")
    proof = v.get("qubitsProof")
    priced = tree_overlay.price_pp(raw, N, [0.01])
    extra = priced["qubits"] - 2 * N
    need(isinstance(proof, dict) and (v.get("claim") or {}).get("qubitsProved") is True, "qubits", PROOF_REFUSAL)
    need(proof.get("n") == N and proof.get("extra") == extra and proof.get("qubits") == priced["qubits"]
         and proof.get("source") == lean_modules.qubits_source(N, extra)
         and proof.get("theorem") == f"{lean_modules.QUBITS_NAMESPACE}.qubits", "qubits",
         f"{PROOF_REFUSAL}: the record's module does not state Q = 2n + e = {priced['qubits']} at n = {N}")
    axioms = v.get("axioms") or {}
    need(all(name in axioms for name in lean_modules.QUBIT_OBLIGATIONS), "qubits",
         f"{PROOF_REFUSAL}: the record has no axiom report for {list(lean_modules.QUBIT_OBLIGATIONS)}")
    widths = v.get("widthsProof")
    code = tree_overlay.width_code(raw, N)
    # The current text, or the one generated before the recursion limit was raised (records verified earlier stay publishable).
    source = next((s for s in (lean_modules.widths_source(N, code), lean_modules.widths_source(N, code, legacy=True))
                   if isinstance(widths, dict) and widths.get("source") == s), lean_modules.widths_source(N, code))
    need(isinstance(widths, dict) and widths.get("code") == code and widths.get("source") == source
         and widths.get("sha256") == hashlib.sha256(source.encode("utf-8")).hexdigest() and widths.get("n") == N
         and widths.get("theorem") == f"{lean_modules.WIDTHS_NAMESPACE}.widths"
         and all(name in axioms for name in lean_modules.WIDTH_OBLIGATIONS), "widths", WIDTHS_REFUSAL)
    kernel = evidence.get("kernel")
    need(kernel is None or kernel.get("widthsModuleSha256") == widths["sha256"], "widths",
         f"{WIDTHS_REFUSAL}: the palette's kernel record names another widths module")
    full = v.get("fullQubitsProof")
    extras = tree_overlay.full_peak_extras(raw)
    need(len(set(extras.values())) == 1, "full-qubits",
         f"{FULL_PROOF_REFUSAL}: the peak extra differs between the exponent widths ({extras})")
    full_extra = next(iter(extras.values()))
    full_source = full_qubits_text(full, full_extra)
    need(full_source is not None and full.get("extra") == full_extra and full.get("source") == full_source
         and full.get("sha256") == hashlib.sha256(full_source.encode("utf-8")).hexdigest()
         and full.get("theorem") == f"{lean_modules.FULL_QUBITS_NAMESPACE}.fullQubits"
         and all(name in axioms for name in lean_modules.FULL_QUBIT_OBLIGATIONS), "full-qubits",
         f"{FULL_PROOF_REFUSAL}: the record's module does not state xW + 8795 + {full_extra}")
    # The axiom report is re-checked as the verifier checked it (`verify.check_axioms`): every module's declarations present, here including the
    # audit's `docBinding`, and no declaration (the report may name more) on an axiom outside `ALLOWED_AXIOMS`. A consistency check of the record
    # (it catches a verifier or parser fault, a stale or hand-edited record), not a trust boundary: the record's claim that each module compiled
    # is taken from the job that compiled them, as before.
    required = [*lean_modules.OBLIGATIONS, *lean_modules.QUBIT_OBLIGATIONS, *lean_modules.WIDTH_OBLIGATIONS, *lean_modules.FULL_QUBIT_OBLIGATIONS]
    need(isinstance(axioms, dict) and all(isinstance(k, str) and isinstance(a, list) and all(isinstance(x, str) for x in a)
                                          for k, a in axioms.items()), "axioms", "the record's axiom report is malformed")
    problems = check_axioms(axioms, required)
    need(not problems, "axioms", "the record's axiom report does not hold: " + "; ".join(problems))
    return {"raw": raw, "policy": policy, "mirror": evidence, "proof": proof, "widths": widths, "fullQubits": full}


# shave begin -- the ancilla-free tree (COMPAT A5)
SHAVE_TREE_SCHEMA = "forshor.shave-tree/v1"
SHAVE_PALETTE_REFUSAL = ("R:shave-tree-palette: a tree's ancilla-free document prints no `board_tables` (what the kernel "
                         "checked of the palette), so its bands carry no palette evidence for this epoch; it is not published")


def check_shave_record(v: Dict[str, Any], *, model: Dict[str, Any], store, need_palette: bool = True) -> Dict[str, Any]:
    """Re-derive what an ancilla-free tree's verification record claims, or raise `TreeRefused`: the printed document is the
    digest's tree, the mirror and the board rules hold, the bands are the tree's, and the document re-binds to its record and
    prices to the record's figures (`verify.shave_tree_priced`, delta 1e-2 only). With `need_palette`, the document's
    `board_tables` and the bands' policy-check evidence are required too. Returns `{"raw", "policy", "mirror", "provider",
    "prices"}`."""
    import json as _json
    from . import verify as _verify

    def need(condition, stage, detail):
        if not condition:
            raise TreeRefused(stage, detail)

    need(isinstance(v, dict) and v.get("schema") == VERIFICATION_SCHEMA and v.get("route") == "tree"
         and v.get("route_variant") == "shave", "format", "not an ancilla-free tree verification record")
    need(v.get("status") == "success", "format", f"the record's verdict is {v.get('status')!r}, not success")
    printed = v.get("printed")
    need(isinstance(printed, dict) and printed.get("schema") == SHAVE_TREE_SCHEMA and isinstance(printed.get("raw"), dict),
         "format", "the record has no printed ancilla-free tree document")
    raw = printed["raw"]
    need(digest_of(raw) == v.get("digest"), "format", "the record's printed tree does not match its digest")
    checked = mirror.check_raw(raw)
    need(checked["admissible"], "mirror", f"the Python mirror refuses the printed tree: {checked.get('problems')}")
    board = v.get("board")
    try:
        boards.check(raw, board)
    except (boards.BoardRefused, KeyError) as refusal:
        raise TreeRefused("board", str(refusal)) from None
    policy = policy_json_of(raw)
    need(v.get("policy") == policy, "format", "the record's bands are not the printed tree's")
    source = v.get("leanSource")
    need(isinstance(source, str), "format", "the record has no Lean source")
    from scripts.ci import policy_source
    try:
        provider, priced = _verify.shave_tree_priced(printed, board, policy_source.declared_leaf(source))
    except _verify.Stop as stop:
        raise TreeRefused("shave", stop.detail if hasattr(stop, "detail") else str(stop)) from None
    prices = _json.loads(_json.dumps(priced["prices"]))
    need((v.get("shave") or {}).get("prices") == prices, "shave",
         "the record's ancilla-free prices are not the ones its document binds to (delta 1e-2 only)")
    evidence = None
    if need_palette:
        need("board_tables" in printed, "palette", SHAVE_PALETTE_REFUSAL)
        evidence, why = store.stomirror(policy, model, "pp")
        need(evidence is not None, "mirror", f"the bands carry no accepted policy-check evidence for this epoch: {why}")
        # COMPAT A5: the kernel block of a shave tree's palette binds the printed circuit (no widths module is built)
        kernel = (((v.get("envelope") or {}).get("record") or {}).get("kernel"))
        need(kernel is None or kernel.get("widthsModuleSha256") == _verify.shave_palette_binding(printed), "palette",
             "the palette's kernel record binds another circuit than the printed shave tree's")
    return {"raw": raw, "policy": policy, "mirror": evidence, "provider": provider, "prices": prices}
# shave end


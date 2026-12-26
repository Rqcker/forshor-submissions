"""The ancilla-free (bit-shaved) PhaseProduct's census provider: the third implementation of `pp_provider.PhaseProduct`.

ForShor lowers a band policy shaved through `PhaseProductLowerer.ofPolicyShaved P` when the submission declares
`def submittedOverflow : Shor.OverflowMode := .shave` (the default `.grow` is omission). This module is the pricing twin of that
lowerer, beside `BandProvider` (`ofPolicy`) and `TreeProvider` (`ofTree`), and answers every question an overlay asks a
provider (`pp_provider` module docstring) from the AF gate law (`shave_law`) instead of the engine's grow-mode bloqs:

  reserve_need(a, b)          (0, 0): every add borrows its own destination's top bit (internal borrow, Lean `L.need = 0`)
  qft_workspace_need(n)       `qftWorkspaceNeedOf` over need 0: (1, 1) at n >= 2
  peak_reserve(a, b, impl)    `TRANSIENT` (0): the board's convention counts a Toffoli as 4 T and 0 qubits
  site_peak / qft_peak /      the engine's shapes (`policy_peak`) over that peak, the balanced split's padding unchanged
  phase_peaks
  site_cost / qft_cost        the AF law of each call (`shave_law.call_child` on signed operands), in `currency`
  expand_sites                the full board's circuit (`circuit`): J5 (default, ForShor's `ReferenceAF.circuitOf`): every
                              `PhaseProdUsing` macro site on its UNEXTENDED registers as the unsigned square+strip site
                              (`shave_law.strip_using`, `AF.fullBoardAF 1`); the drop-in (reference only): the engine's own
                              balanced expansion with a holder whose reserve is 0
  coherent(delta)             the whole run in `fullalg.price_full(..., detail=True)`'s shape: parts, totals, the run's
                              rotation total R and the one global eps = 0.5 delta / R (`sto_currency.rotation_eps`)
  hybrid(delta)               the ancilla-free HRS-PP-hybrid (`Hybrid.AFProvider.afProvider`), semiclassical readout: every
                              core site an unsigned AF product on its unextended registers, every transform the AF CT
  leaf_census                 refused (`R:shave-leaf`): an AF leaf is a CPhase grid, and the leaf forks are not built yet
  standalone_schedule         refused (`R:shave-primitive`)

WHAT IS PRICED. One circuit for Q and T (C §2.4): Toffoli-level Cuccaro halves with diagonal taps, the borrowed carry, signed
children with compensation taps, a CPhase-grid leaf, no `Negate`/`AddScaled` LowGate. Two currencies (`shave_law.CURRENCIES`):
`lean` (ForShor's literal LowGate: CPhase = 3 Phase + 2 CNOT, CCPhase = 2 Toffoli + 5 Phase; what `ir_v1` expands a printed IR
to, so the IR agreement compares like with like) and `merged` (the phase polynomial). `SHIPPED_CURRENCY` ranks; the other is
published beside it. The strict convention is published beside the board's (`qubitConvention`, `qubitsStrict` = Q + 1 for a
4-T Toffoli with its clean ancilla; `tStrict` = T + 3 per in-place Toffoli at the same Q).

OPTIONS THE LOWERING MAKES MOOT. AF emits no `Negate` and runs no table `addScaled` program, so a declared scratch negation
(`negation := .scratch`) and the bit-sliced adder (`slicedAdd`) name gates the circuit lacks. They are admitted and
CANONICALISED to the default (`canonicalise`): the printed document, the price and the identity are those of the default
declaration, `negation_overlay` and `sliced_add_overlay` are bypassed explicitly, and the panel says so
(`shave.canonicalised`). Two submissions that differ only there are one result (a caught repeat).

Nothing under `evaluation/engine` changes; the engine is used as a library only (C §2.1), so no epoch moves.
"""
from __future__ import annotations

from collections import Counter
from typing import Any, Dict, NamedTuple, Optional, Tuple

from . import pp_provider, shave_law

RULE = "shave-site/v1"
#: The currency that ranks an AF row, and the one published beside it.
SHIPPED_CURRENCY = "lean"
OTHER_CURRENCY = {"lean": "merged", "merged": "lean"}
#: The extra live qubits of one AF product under the board's convention (Toffoli 0 qubits); the strict convention adds one.
TRANSIENT = 0
STRICT_EXTRA_QUBITS = 1
STRICT_T_PER_TOFFOLI = 3
#: The overflow selector's printed record (ForShor `Framework/OverflowMode.lean`, when it lands) and its values.
OVERFLOW_SCHEMA = "forshor.overflow/v1"
OVERFLOW_KEY = "submitted_overflow"
#: The document a `.shave` policy prints (`shave_ir.DOCUMENT_SCHEMA`).
SHAVE_DOCUMENT_SCHEMA = "forshor.shave/v1"
#: Every document that carries ForShor's `"submitted_overflow": "shave"` string: the two `.shave` documents of the PhaseProduct
#: board (per-width v1, symbolic v2) and the PhaseTripleProduct policy document with the AF keys merged in.
SHAVE_DOCUMENT_SCHEMAS = (SHAVE_DOCUMENT_SCHEMA, "forshor.shave/v2", "forshor.ptp-policy-submission/v1")
SHAVE = "shave"
#: A tree's `.shave` document (`AFSymbolic.treeDocumentJson`, lowerer `ofTreeShaved`): refused by name (`R:shave-tree`).
SHAVE_TREE_SCHEMA = "forshor.shave-tree/v1"
MODEL_PP = {"id": RULE, "board": "pp", "engine": "evaluation/engine (the epoch's engineRevision), as a library only",
            "leaf": "CPhase grid (wx * wz CPhase), merged linear phases in the merged currency",
            "adder": "Toffoli-level Cuccaro halves with diagonal taps, borrowed carry (internal borrow)",
            "children": "signed children (SignedPhaseProd) with compensation taps; per point, from the table's points",
            "negation": "none emitted (classical sign tracking)", "widths": "native (k - 1 limbs of floor(w / k), top limb the rest)",
            "qubits": "operand registers only: Q = 2n under the board convention (Toffoli 0 qubits)",
            "currency": "T = 4*(Toffoli + 2*CCPhase) + R*(3.075*log2(1/eps) + 0.86), eps = 0.5*delta/R"}
MODEL_FULL = dict(MODEL_PP, id=RULE.replace("site", "site-full-j5"), board="full", circuit="j5",
                  census="PolicyShorCore.raw_sites, every PhaseProdUsing macro site (grown widths a, b) as the unsigned "
                         "square+strip site on (a - 1, b - 1), rho = 1 (AF.fullBoardAF 1, shave_using); QFT twiddles "
                         "(left+1, right+1) at every split (shave_qft); the template's own arithmetic priced by the engine",
                  qubits="live peak of ForShor's AF reference circuit (ReferenceAF.circuitOf): the base registers plus the "
                         "Step-3 comparator's 3, every AF site 0 (12,893 coherent / 8,799 semiclassical at 2048)")
#: The balanced reference drop-in (`shave_submission_correct_balanced`): computable for reference, never the board's price.
MODEL_FULL_DROPIN = dict(MODEL_PP, id=RULE.replace("site", "site-full-dropin"), board="full", circuit="dropin",
                         census="PolicyShorCore.raw_sites, balanced calls expanded by expand_sites with reserve 0; QFT "
                                "twiddles (left+1, right+1) at every split; the template's own arithmetic priced by the engine",
                         qubits="live peak of the balanced reference circuit (orderFindingQubitsU's shape) with an AF peak of "
                                "0 per product: 13,191 / 9,097 (no theorem states it)")
MODEL_HYBRID = dict(MODEL_PP, id=RULE.replace("site", "site-hybrid"), board="full", circuit="hybrid",
                    census="hybrid_census.expected_sites(d, w, 0) per round: every product (grown widths a, b) an unsigned "
                           "AF product on (a - 1, b - 1) (shave_unsigned), every transform the AF Cooley-Tukey (shave_ct: "
                           "unsigned (floor(m/2), ceil(m/2)) twiddles), the skeleton (2 Toffoli, 2 phase gradients) as the "
                           "hybrid prices it; exponent_bits rounds, exponent_bits - 1 feed-forward rotations (semiclassical)",
                    qubits="the hybrid core's base d + w + 4 (control, flag, data, carry, work, Step-4 helper); every AF "
                           "site and transform 0: 4,399 at 2048 (Ross-Selinger; the mixed fallback adds one measured ancilla)")
#: The circuits the full board prices: J5 (the board's) and the drop-in (reference only).
CIRCUITS = ("j5", "dropin")
COMPARATORS = ("scratch", "hybrid")
#: J5's site names: one unsigned AF product on unextended registers (`AF.lowerPhaseProdUsingAF`), plain and controlled.
AF_USING = ("af_phase_product", "af_cphase_product")
#: Every refusal this route names (`R:shave-*`), with neutral text (memory `feedback_no_known_issues_in_public`).
REFUSALS = {
    "R:shave-pending": "the ancilla-free lowering (`submittedOverflow := .shave`) is not offered on this board at this verifier "
                       "pin yet",
    "R:shave-selective-kick": "the ancilla-free PhaseProduct is not combined with a `selectiveKick` phase-product step",
    "R:shave-primitive": "the ancilla-free lowering with a catalytic primitive (`submittedPrimitive := .catalyticB2` or "
                         "`.adaptiveB3`) is not offered yet",
    "R:shave-leaf": "the ancilla-free lowering with a `uniform` or `cma` PhaseProduct leaf is not offered yet",
    "R:shave-leaf-rotations": "the ancilla-free lowering takes a `rotations` PhaseProduct leaf of a method it prices "
                              "(`.fallback`, `.mixedFallback`, `.direct`) only",
    "R:shave-hybrid": "the ancilla-free HRS-PP-hybrid is offered with either Step 3 (borrowed-helper, flag-carry) and "
                      "approximate-CT cuts whose ledger fits the pool, on the a = -M route A; a catalytic route (B-Y, "
                      "B-ext, B-pp) is offered beside a catalytic comparator QFT family",
    "R:shave-aqft": "the ancilla-free PhaseProduct beside an approximate-QFT driver is not offered yet",
    "R:shave-design": "the ancilla-free PhaseProduct takes a full-run design of synthesis methods and Ross-Selinger QFT "
                      "families (exact, or approximate: truncated AF twiddles) only",
    "R:shave-synthesis": "the ancilla-free PhaseProduct takes a synthesis-only full-run design (a method per QFT family, "
                         "phase-product step or the global one) beside the semiclassical readout or the ancilla-free "
                         "HRS-PP-hybrid, and one method per rotation",
    "R:shave-delta": "an ancilla-free row is priced and published at delta 1e-2 only",
    "R:shave-quotient-pending": "use a named quotient-stream profile with the semiclassical readout",
    "R:shave-quotient-kick": "the quotient-stream circuit needs a supported kick form and a gradient within budget",
    "R:shave-phase-step": "the ancilla-free PhaseProduct beside a catalytic phase-product step is not offered yet",
    "R:shave-ptp": "the PhaseTripleProduct board takes a PhaseTripleProduct policy's ancilla-free lowering "
                   "(`ShavedPTPProvider`), not a PhaseProduct provider",
    "R:shave-tree": "a tree's ancilla-free lowering is offered on the PhaseProduct board and on the full board (J5 or the AF "
                    "hybrid through ofTreeShaved) as its document prints it; this tree's document prints its full board "
                    "refused",
    "R:shave-table": "a table of this policy is not one the ancilla-free lowering takes",
    "R:shave-lean-peak": "an ancilla-free Q is labelled Lean-evaluated only by the ancilla-free peak theorem, never by a "
                         "grow-mode proof",
}


#: The ForShor theorems that can label an AF row's Q, the circuit each one states, and the Q it states. A label is put on a
#: panel only when the priced circuit IS that circuit, the panel's Q is the stated one, and the pinned ForShor ships the
#: theorem (`policy_source.SHAVE_PINS[ref]["theorems"]`); otherwise the Q stays "evaluated" (`proof_record`).
PROOF_LABELS = {
    "pp": {"package": "P-AF3", "theorems": ["Shor.PhaseProductLowerer.ofPolicyShaved_signedPhaseProductQubits"],
           "circuit": "pp", "states": "the ancilla-free signed phase product on x, z peaks at x.width + z.width (2n), every policy"},
    "pp-tree": {"package": "P-AF4", "theorems": ["Shor.PhaseProductLowerer.ofTreeShaved_signedPhaseProductQubits"],
                "circuit": "pp-tree", "states": "the ancilla-free signed phase product of a tree (ofTreeShaved P t) peaks at "
                                                "x.width + z.width (2n), every tree"},
    "ptp": {"package": "P-AF6", "theorems": ["Shor.PTP.AF.shaved_qubits"],
            "circuit": "ptp", "states": "the ancilla-free PhaseTripleProduct touches only its three operands (3n), every PTP "
                                         "policy and slice policy"},
    "full-j5-coherent": {"package": "P-AF7b", "theorems": ["Shor.PhaseProductLowerer.ReferenceAF.j5CoherentPeak2048"],
                         "circuit": "full-j5", "readout": "coherent", "qubits": 12893,
                         "states": "the J5 square+strip AF reference circuit (`AF.fullBoardAF 1`), coherent readout, exponent "
                                   "4,095: 12,893 at 2048 (AfPp2048)"},
    "full-j5-semiclassical": {"package": "P-AF7b", "theorems": ["Shor.PhaseProductLowerer.ReferenceAF.j5SemiclassicalPeak2048"],
                              "circuit": "full-j5", "readout": "semiclassical", "qubits": 8799,
                              "states": "the J5 square+strip AF reference circuit, semiclassical readout: 8,799 at 2048"},
    "hybrid-coherent": {"package": "P-AF14", "theorems": ["Shor.IR.HRSHybrid.ShaveCert.afHybrid_coherent_peak2048"],
                        "circuit": "full-hybrid", "readout": "coherent", "qubits": 8495,
                        "states": "the coherent AF hybrid peaks at register_width + 4398 + 2 = 8,495 at exponent_bits 4,095, "
                                  "register_width 4,095, every policy"},
    "full-j5-tree-coherent": {"package": "P-AF12 (tree)",
                              "theorems": ["Shor.PhaseProductLowerer.ReferenceAF.j5TreeCoherentPeak2048"],
                              "circuit": "full-j5-tree", "readout": "coherent", "qubits": 12893,
                              "states": "J5 through the tree lowerer (ofTreeShaved), coherent readout: 12,893 at "
                                        "exponent_bits 4,095, register_width 4,095"},
    "hybrid-tree-coherent": {"package": "P-AF14 (tree)",
                             "theorems": ["Shor.IR.HRSHybrid.ShaveCert.afTreeHybrid_coherent_peak2048"],
                             "circuit": "full-hybrid-tree", "readout": "coherent", "qubits": 8495,
                             "states": "the coherent AF hybrid through the tree lowerer: 8,495 at exponent_bits 4,095, "
                                       "register_width 4,095"},
    "hybrid-tree": {"package": "P-AF9 (tree)", "theorems": ["Shor.IR.HRSHybrid.ShaveCert.afTreePeak2048"],
                    "circuit": "full-hybrid-tree", "readout": "semiclassical", "qubits": 4399,
                    "states": "the measured AF hybrid through the tree lowerer: 4,399"},
    "full-j5-tree-semiclassical": {"package": "P-AF12 (tree)",
                                   "theorems": ["Shor.PhaseProductLowerer.ReferenceAF.j5TreeSemiclassicalPeak2048"],
                                   "circuit": "full-j5-tree", "readout": "semiclassical", "qubits": 8799,
                                   "states": "J5 through the tree lowerer, semiclassical readout: 8,799"},
    # HANDOVER_SUBS_PINS19: the theorems (P-Q4, proved at DL18), not their statements, so SHAVE_PINS can list them
    "quotient": {"package": "P-Q4", "theorems": ["Shor.AF.Quotient.quotientPeak2048"],
                 "circuit": "full-quotient", "readout": "semiclassical", "qubits": 4412,
                 "states": "the AF quotient-stream board (W1): 1 + 2049 + 2347 + 1 plus Step 4's +14 window = 4,412"},
    "quotient-tree": {"package": "P-Q4 (tree)", "theorems": ["Shor.AF.Quotient.quotientTreePeak2048"],
                      "circuit": "full-quotient-tree", "readout": "semiclassical", "qubits": 4412,
                      "states": "the AF quotient-stream board through the tree lowerer: 4,412"},
    "hybrid": {"package": "P-AF9", "theorems": ["Hybrid.AFProvider.afPeak2048_shaved"], "circuit": "full-hybrid",
               "readout": "semiclassical", "qubits": 4399,
               "states": "the ancilla-free HRS-PP-hybrid core: data + work + 4 = 4,399 at 2048, Ross-Selinger"},
}
# lane B (by hand): the flag-carry Step 3 (B1) and the approximate-CT cuts (B2) state the hybrid's figures
for _v, _pre, _pkg, _what in (("flag", "afFlag", "B1", "flag-carry Step 3"), ("cut", "afCut", "B2", "approximate-CT cuts")):
    for _tree in (False, True):
        _t = "Tree" if _tree else ""
        _c = "full-hybrid-tree" if _tree else "full-hybrid"
        _m = f"Shor.IR.HRSHybrid.ShaveCert.af{_t}{_pre[2:]}Peak2048" + ("" if _tree else "_shaved")
        _h = f"Shor.IR.HRSHybrid.ShaveCert.af{_t}{_pre[2:]}Hybrid_coherent_peak2048"
        PROOF_LABELS[f"hybrid{'-tree' if _tree else ''}-{_v}"] = {
            "package": _pkg + (" (tree)" if _tree else ""), "theorems": [_m], "circuit": _c, "variant": _v,
            "readout": "semiclassical", "qubits": 4399, "states": f"the measured AF hybrid with the {_what}: 4,399"}
        PROOF_LABELS[f"hybrid{'-tree' if _tree else ''}-{_v}-coherent"] = {
            "package": _pkg + (" (tree)" if _tree else ""), "theorems": [_h], "circuit": _c, "variant": _v,
            "readout": "coherent", "qubits": 8495, "states": f"the coherent AF hybrid with the {_what}: 8,495"}
#: The circuit each board's AF row prices: the PhaseProduct, the PhaseTripleProduct, and on the full board ForShor's J5
#: circuit (`ReferenceAF.circuitOf`, P-AF7b) or, with the HRS-PP-hybrid comparator, the AF hybrid (P-AF9). The balanced
#: drop-in is computable for reference (`ShavedProvider(circuit="dropin")`) and labelled by nothing.
PRICED_CIRCUIT = {"pp": "pp", "ptp": "ptp", "full": "full-j5", "full-dropin": "full-dropin", "hybrid": "full-hybrid",
                  "quotient": "full-quotient", "quotient-tree": "full-quotient-tree",
                  "pp-tree": "pp-tree", "full-tree": "full-j5-tree", "hybrid-tree": "full-hybrid-tree"}
#: A mixed-fallback (or fallback) rotation holds one measured ancilla while it is in flight (`fallback_overlay.QUBIT_RULE`),
#: and only then. Lean's labels state the Ross-Selinger peak; the mixed-fallback peak is derived per window
#: (`mf_peak_extra`): J5's peak window (the Step-3 comparator, +3) has no rotation and its rotating windows reach at most +3,
#: so J5 stays 12,893 / 8,799; every AF hybrid window is +0 and rotates, so the hybrid is 4,400.
MF_EXTRA_QUBITS = 1


#: The panel's strings (campaign BUILD_SCOPE §1b, "Canonical qubit labels"; HG4 lens B S1-S5).
LABEL_BASE = {False: "ancilla-free", True: "ancilla-free PhaseProduct arithmetic"}
LABEL_MF = ", plus one measured ancilla"
STRICT_RULE = "Q + 1 on the same synthesis: a 4-T in-place Toffoli with its clean ancilla"
SYNTHESES = ("ross-selinger", "mixed-fallback", "fallback", "direct", "mixed")


def holds_clean(circuit: str, readout: Optional[str] = None, widths: Optional[Dict[str, int]] = None):
    """The clean qubits a circuit holds beside its operands, per circuit (Lean's live set; lens B S4)."""
    if circuit == "j5":
        sw = (widths or {}).get("scratchW", 4398)
        return [f"the scratch comparator register ({sw:,})", "the carry", "the flag",
                "the Step-3 comparator window (+3, the peak)", "the QFT twiddles' two extension bits (below the peak)"]
    if circuit == "quotient":
        return ["the flag", "the carry", "Step 4's valid, greater and first-difference index (+14, the peak)"]
    if circuit == "hybrid":
        out = ["the flag", "the carry", "the Step-4 helper"]
        if readout == "coherent":
            out.append("the inverse exponent QFT's two extension bits (the peak)")
        return out
    return []


def finalize_block(block: Dict[str, Any], *, circuit: str, readout: Optional[str] = None, mf: bool = False,
                   qubits_rs: Optional[int] = None, exponent_bits: Optional[int] = None,
                   widths: Optional[Dict[str, int]] = None, method: Optional[str] = None,
                   methods: Optional[Dict[str, str]] = None) -> Dict[str, Any]:
    """The `shave` block in the canonical label scheme: the ranked Q of the row's synthesis (`qubits`), its strict figure on
    the SAME synthesis (+1), the Ross-Selinger Q beside it, `qubitsStatus` (lean-certified for the RS theorem's figure,
    derived for a mixed-fallback one), `synthesis`, the per-circuit clean qubits and the chip label, and on the full board
    Lean's exponent pair `{exponentBits, registerWidth}`, and the certificate's printed status."""
    holds = holds_clean(circuit, readout, widths)
    q = int(block["qubits"])
    if mf and method is None:
        method = "mixed_fallback"
    used = set(dict(methods or {}).values()) | ({method} if method else set())
    channel = bool(used & set(CHANNEL_METHODS))
    synthesis = (SYNTHESIS_OF[method] if method and not methods else
                 "mixed" if len(used) > 1 else SYNTHESIS_OF[next(iter(used))] if used else "ross-selinger")
    block.update(synthesis=synthesis, qubitsRossSelinger=int(q if qubits_rs is None else qubits_rs),
                 qubitsStatus="derived" if channel else "lean-certified", qubitsStrict=q + STRICT_EXTRA_QUBITS,
                 qubitsStrictRule=STRICT_RULE, holdsClean=holds, label=LABEL_BASE[bool(holds)] + (LABEL_MF if channel else ""),
                 certificateStatus=(block.get("irAgreement") or {}).get("certificateStatus"))
    if methods:
        block["synthesisMethods"] = dict(sorted(methods.items()))
    for k in ("exponentWidth", "exponentRegisterQubits"):
        block.pop(k, None)
    if exponent_bits is not None:
        block["exponent"] = {"exponentBits": int(exponent_bits),
                             "registerWidth": int(exponent_bits) if readout == "coherent" else 1}
    rsmf = block.get("rsMf")
    if isinstance(rsmf, dict):
        for k in ("exponentWidth", "qubitsRossSelinger", "qubitsStatus"):
            rsmf.pop(k, None)
    return block


def mf_peak_extra(windows) -> int:
    """The peak extra over the base registers when every rotation holds one measured ancilla while it runs: the maximum over
    the run's windows `(name, transient, rotating)` of the window's transient qubits, plus the ancilla where it rotates."""
    return max(t + (MF_EXTRA_QUBITS if rot else 0) for _name, t, rot in windows)


def pinned_theorems() -> frozenset:
    """The AF theorems the pinned ForShor ships (`policy_source.SHAVE_PINS`), empty until the pin moves."""
    import sys
    from pathlib import Path
    root = str(Path(__file__).resolve().parents[2])
    if root not in sys.path:
        sys.path.insert(0, root)
    from scripts.ci import policy_source as ps
    entry = ps.SHAVE_PINS.get(ps.pinned_forshor_ref())
    return frozenset(entry.get("theorems", ())) if isinstance(entry, dict) else frozenset()


def proof_record(board: str, qubits: int, n: int, *, readout: str = "coherent", variant: str = "plain") -> Dict[str, Any]:
    """The proof that labels this board's AF Q, or why none does (C §4.6; `R:shave-lean-peak` keeps grow proofs off). `board`
    is a `PRICED_CIRCUIT` key: `full` is the J5 circuit, `hybrid` the AF hybrid, `full-dropin` the reference drop-in. A full-board
    theorem states its Q at n = 2048 for one readout; the panel's Q must be that Q (a mixed-fallback Q, label + 1, is not)."""
    circuit = PRICED_CIRCUIT[board]
    want = {"pp": 2 * n, "ptp": 3 * n, "pp-tree": 2 * n}.get(board)
    for key, label in PROOF_LABELS.items():
        if label["circuit"] != circuit or label.get("readout", readout) != readout \
                or label.get("variant", "plain") != (variant if circuit.startswith("full-hybrid") else "plain"):
            continue
        shipped = pinned_theorems()
        stated = want if want is not None else label["qubits"]
        if qubits != stated:
            return {"label": None, "package": label["package"], "theorems": label["theorems"],
                    "why": f"{label['package']} states {stated:,} qubits and this row prices {qubits:,}"
                           + (" (the mixed fallback's measured ancilla, +1, is not in the theorem)"
                              if qubits == stated + MF_EXTRA_QUBITS else "")}
        if label.get("statement"):
            return {"label": None, "package": label["package"], "theorems": label["theorems"],
                    "why": f"{label['theorems'][0]} is a Lean statement whose proof is open ({label['package']})"}
        if not set(label["theorems"]) <= shipped:
            return {"label": None, "package": label["package"], "theorems": label["theorems"],
                    "why": "the pinned verifier does not ship this theorem yet"}
        return {"label": "kernel-checked", "package": label["package"], "theorems": label["theorems"],
                "states": label["states"]}
    if circuit == "full-dropin":
        return {"label": None, "why": "the balanced reference drop-in (shave_submission_correct_balanced, 13,191 coherent / "
                                      "9,097 semiclassical) is a reference figure: no theorem states its peak and the board "
                                      "prices ForShor's J5 circuit"}
    return {"label": None, "why": f"no AF theorem states the {readout} readout of {circuit}"}


def refuse(rid: str, detail: str = "") -> None:
    raise ValueError(f"{rid}: {REFUSALS[rid]}" + (f" ({detail})" if detail else ""))


#: The one delta an AF row is priced and published at (COMPAT A7, owner 2026-12-11). A grow-mode row keeps every delta.
SHAVE_DELTA = "1e-2"


def check_delta(delta_key) -> None:
    """Refuse an AF price at any delta but `SHAVE_DELTA` (`R:shave-delta`), before any other check."""
    if delta_key != SHAVE_DELTA:
        refuse("R:shave-delta", f"not {delta_key}")


def _full():
    from . import tree_overlay
    return tree_overlay._full()


#: The cells this route prices today (C §1.3, stage S1): the PhaseProduct board, and the full order-finding board's
#: coherent reference run and semiclassical readout. Each other option is refused by its own id until its cell is built and
#: pinned by a census row.
BOARDS = ("pp", "full")
#: The rotation methods an AF row's leaf or synthesis-only design takes (Lean `PhaseLeaf.rotations m`, `RotationBackend`),
#: and the ones that hold one measured ancilla while a rotation runs (`fallback_overlay.CHANNELS`).
ROTATION_METHODS = ("fallback", "mixed_fallback", "direct")
CHANNEL_METHODS = ("fallback", "mixed_fallback")
#: The synthesis label each method reads as (BUILD_SCOPE §1b).
SYNTHESIS_OF = {"ross_selinger": "ross-selinger", "fallback": "fallback", "mixed_fallback": "mixed-fallback", "direct": "direct"}


def leaf_method(leaf) -> Optional[str]:
    """The rotation method of a declared `.rotations m` PhaseProduct leaf (`fallback`, `mixed_fallback`, `direct`), or None
    for no leaf, the default and any other form. Every rotations leaf is offered beside `.shave` (Lean's `shaveLeaf` admits
    the rotations forms; the AF leaf is a CPhase grid and the declaration names how its rotations are synthesised)."""
    if leaf is None:
        return None
    from . import pp_leaf_overlay
    try:
        lf = pp_leaf_overlay._leaf(leaf)
    except ValueError:
        return None
    return lf.method if lf.form == "rotations" and lf.method in ROTATION_METHODS else None


def mf_leaf(leaf) -> bool:
    return leaf_method(leaf) == "mixed_fallback"


LEAF_QUBITS_STATUS = ("derived (not Lean-certified): a fallback or mixed-fallback ancilla is live only while a rotation runs; "
                      "Q is the peak over the windows of transient + 1 where a re-synthesised rotation runs (mf_peak_extra); "
                      "a direct rotation holds none")


def window_q(base: int, windows, method: str) -> int:
    """The Q of a run whose rotations take `method`: the base plus the windows' peak, + 1 where a channel method rotates."""
    return int(base) + (mf_peak_extra(windows) if method in CHANNEL_METHODS else max(t for _n, t, _r in windows))


def mf_leaf_block(*, base_T: float, base_qubits: int, rotations: int, mf_rotations: int, delta_key: str, rs_rate: float,
                  rs_eps: float, qubits: int, sites: Optional[Dict[str, int]] = None,
                  method: str = "mixed_fallback", pool=None) -> Dict[str, Any]:
    """The priced `.rotations m` leaf of an AF row (`phase_leaf.PRICE_SCHEMA`, `mapping.check_leaf_block`): the phase
    products' `mf_rotations` re-synthesised by `m` at the run's tolerance (eps = pool / R, the run's other rotations stay
    Ross-Selinger), an expected T, and Q the window-derived one (`qubits`: + 1 for fallback / mixed fallback, + 0 direct).
    `pool`: the synthesis budget when another ledger is carved from the pool first (the approximate-QFT driver's)."""
    from . import fallback_overlay, phase_leaf, pp_leaf_overlay
    if method not in ROTATION_METHODS:
        raise ValueError(f"unknown leaf method {method!r}")
    pool = pp_leaf_overlay.pool_of(delta_key) if pool is None else pool
    eps = pool / int(rotations)
    if abs(float(eps) - float(rs_eps)) > 1e-12 * float(rs_eps):
        raise ValueError(f"the run's tolerance {rs_eps!r} is not the pool over its {rotations} rotations")
    try:
        rate = fallback_overlay.method_rates([method], eps)[method]
    except ValueError as error:
        refuse("R:shave-leaf-rotations", str(error))
    ranked = float(base_T) + int(mf_rotations) * (float(rate["rate"]) - float(rs_rate))
    rate_params = ({"rateKind": "law", "lawA": rate["a"], "lawB": rate["b"]} if rate.get("kind") == "law" else
                   {"rateKind": "table", **{k: rate[k] for k in ("n", "mean", "sd", "upper", "gridEps", "table_sha256")
                                            if k in rate}})
    out = {"schema": phase_leaf.PRICE_SCHEMA, "form": "rotations", "method": method, "rule": f"shave-leaf-{method}/v1",
           "rankedT": ranked, "tKind": "expected",
           "params": {"eps": float(eps), "epsExact": str(eps), "epsDia": str(2 * eps), "rotations": int(mf_rotations),
                      "runRotations": int(rotations), "tPerRotation": float(rate["rate"]),
                      "tPerRotationRossSelinger": float(rs_rate), **rate_params,
                      "baseT": float(base_T), "baseQubits": int(base_qubits),
                      "measuredAncillaQubits": int(qubits) - int(base_qubits), "qubitsStatus": LEAF_QUBITS_STATUS},
           "ledger": {"delta": str(pp_leaf_overlay.delta_of(delta_key)), "pool": str(pool), "rotations": int(rotations),
                      "perRotation": str(eps), "total": str(eps * int(rotations)), "closes": eps * int(rotations) <= pool},
           "qubits": int(qubits)}
    if sites is not None:
        out["sites"] = dict(sites)
    return out


#: The scopes a synthesis-only design names (`fallback_overlay.split_rotations`' map): the global method, the QFT families
#: and the phase-product steps.
DESIGN_SCOPES = ("global", "data", "work", "scratch", "comparator", "step1", "step2", "step4", "step5")


def check_synthesis_design(rotations, *, measured: bool, hybrid: bool) -> None:
    """Validate synthesis scopes against the selected AF circuit and readout."""
    if not isinstance(rotations, dict) or not rotations:
        refuse("R:shave-synthesis", f"a synthesis-only design is a {{scope: method}} map, not {rotations!r}")
    for scope, method in rotations.items():
        rs_override = (scope in ("step1", "step2", "step4", "step5")
                       and method == "ross_selinger" and rotations.get("global") in ROTATION_METHODS)
        if not measured and scope == "exponent":
            if method in ROTATION_METHODS or (method == "ross_selinger" and rotations.get("global") in ROTATION_METHODS):
                continue
        if scope not in DESIGN_SCOPES or (method not in ROTATION_METHODS and not rs_override):
            refuse("R:shave-synthesis", f"{scope!r}: {method!r} is not a scope and method a synthesis-only design takes")
        if hybrid and scope == "scratch":
            refuse("R:shave-synthesis", "'scratch' beside the HRS-PP-hybrid: the hybrid has no scratch register")
        if not hybrid and scope == "comparator":
            refuse("R:shave-synthesis", "'comparator' names the HRS-PP-hybrid's transforms")


def reference_design(design):
    """The approximate Ross-Selinger families of a full-run QFT design (`shave_qft_band.plan_of`, priced as truncated AF
    twiddles, COMPAT A4), or None when every family is the reference twiddles (absent, or Ross-Selinger exact: the AF
    circuit unchanged). A catalytic family (A6) or a malformed design is refused by name (`R:shave-design`)."""
    if not design:
        return None
    from . import shave_qft_band
    try:
        plan = shave_qft_band.plan_of(design)
    except ValueError as error:
        refuse("R:shave-design", str(error))
    return plan or None


class BoundHybrid(NamedTuple):
    """An AF comparator bound to the submitted source and the checked full-board IR."""
    readout: str
    evidence: Dict[str, Any]


def is_af_hybrid(hybrid) -> bool:
    """Local pricing takes a selector; publication carries the binding as well."""
    return isinstance(hybrid, BoundHybrid) or hybrid is True or hybrid == "hrs-pp-hybrid"


def _leaf_rid(leaf) -> str:
    """A declared leaf's id: the `uniform` and `cma` leaves are ForShor's `shaveLeaf` refusal (`R:shave-leaf`); a `rotations`
    method other than the default is not offered here yet (`R:shave-leaf-rotations`)."""
    form = getattr(leaf, "form", None) if not isinstance(leaf, dict) else leaf.get("form")
    return "R:shave-leaf" if form in ("uniform", "cma") else "R:shave-leaf-rotations"


def price_ptp_views(pp: "ShavedPTPProvider", title: str, delta_key: str, boards, *, negation=None, sliced=None,
                    **options) -> Dict[str, Dict[str, Any]]:
    """`pricing.price_views` for an ancilla-free PhaseTripleProduct row: its own board only, the scratch negation and the sliced
    adder canonicalised (the AF circuit has neither gate), every other option refused by its `R:shave-*` id."""
    from .mapping import DELTA_VALUES
    check_delta(delta_key)
    boards = list(boards)
    if boards != ["ptp"]:
        raise ValueError(f"an ancilla-free PhaseTripleProduct row is priced on the ptp board only, not {boards}")
    pp.canonicalised.update(canonicalise(negation=negation, sliced=sliced))
    leaf = options.pop("leaf", None)
    from . import signed_product_leaf as _spl
    if leaf is not None and _spl.is_form(leaf):
        from .shave_signed_product import PTP_REFUSAL
        raise ValueError(PTP_REFUSAL)                    # Lean's `leaf_ptp` (af/build15: refused at `.grow` and beside `.shave`)
    if leaf is not None and leaf_method(leaf) is None:
        refuse(_leaf_rid(leaf))
    primitive = options.pop("primitive", None)
    for key, rid in (("full_primitive", "R:shave-primitive"), ("hybrid", "R:shave-hybrid"),
                     ("aqft", "R:shave-aqft"), ("design", "R:shave-design"), ("fallback", "R:shave-synthesis")):
        if options.pop(key, None):
            refuse(rid)
    form = None
    if primitive:
        # lane B (B-PTP, Lean `shavePrimitivePTP`): catalyticB2 -> the kick-form PTP on AF-B2u, adaptiveB3 -> AF-B3
        from . import shave_kick
        backend = primitive.get("backend") if isinstance(primitive, dict) else primitive
        try:
            form = shave_kick.form_of(backend)
        except ValueError as error:
            refuse("R:shave-primitive", str(error))
        if form is None or leaf is not None:
            refuse("R:shave-primitive", "one phase form per rotation: a kick-form primitive, or a rotations leaf")
    if options.pop("measured", False):
        raise ValueError("readout qualification only supports PhaseProduct: the PhaseTripleProduct board has no order-finding "
                         "run, so no readout is priced on it")
    options.pop("board_q", None)
    options.pop("preparation", None)
    options.pop("pricer", None)
    if options:
        raise ValueError(f"unknown pricing options {sorted(options)}")
    view = pp.ptp_view(pp.n, DELTA_VALUES[delta_key], title)
    method = leaf_method(leaf)
    if method is not None:
        # every rotation of the AF PhaseTripleProduct is a phase-product rotation; its one window rotates: 3n + 1 under a
        # channel method, 3n direct
        view["leaf"] = mf_leaf_block(base_T=view["T"], base_qubits=view["qubits"], rotations=view["shave"]["rotations"],
                                     mf_rotations=view["shave"]["rotations"], delta_key=delta_key,
                                     rs_rate=view["t_breakdown"]["ts_per_rotation"], rs_eps=view["t_breakdown"]["rotation_eps"],
                                     qubits=window_q(view["qubits"], [["ptp", 0, True]], method), method=method)
        view["shave"]["rsMf"] = {"qubitsMixedFallback": window_q(view["qubits"], [["ptp", 0, True]], "mixed_fallback"),
                                 "priced": method, "qubitsStatusRule": LEAF_QUBITS_STATUS}
        view["shave"]["qubits"] = view["leaf"]["qubits"]
        view["shave"]["tStrict"] = view["leaf"]["rankedT"] + STRICT_T_PER_TOFFOLI * view["shave"]["inPlaceToffoli"]
    if form is not None:
        from . import shave_kick
        k = shave_kick.price_ptp(pp.tbands, pp.pbands, pp.n, form[0], delta_key=delta_key)
        kind = "deterministic" if k["tKind"] == "deterministic" else "expectedAdaptive"
        view["primitive"] = {"mode": "shave-kick-ptp", "backend": "catalytic-b2" if form[0] == "b2u" else "adaptive-b3",
                             "rankedT": k["T"], "rankedTKind": kind,
                             **({"tDeterministic": k["T"]} if kind == "deterministic" else {"tExpectedAdaptive": k["T"]}),
                             "qubits": k["qubits"], "kick": {key: v for key, v in k.items() if key != "T"}}
        # The strict convention charges one T above the B2 kick at every site; the adaptive probe's price is already
        # an expectation over the whole kick, so its strict T is its T.
        view["shave"].update(tStrict=k.get("tStrict", k["T"]),
                             tStrictRule="T + 1 per site kick" if "tStrict" in k else "T (the probe's expectation)")
        view["shave"].update(qubits=k["qubits"], kick={"form": k["form"], "b": k.get("b"), "sites": k["sites"],
                                                       "AND": k["AND"], "qubitsStatus": "derived"})
    finalize_block(view["shave"], circuit="ptp", method=method, qubits_rs=view["qubits"])
    if form is not None:
        view["shave"].update(qubitsStatus="derived", qubitsStrict=view["shave"]["qubits"] + STRICT_EXTRA_QUBITS,
                             # BUILD_SCOPE §1b: the AF-B2u / B2r / B3 chip; the slices' controlled taps hold the transient
                             label=shave_kick.LABEL + shave_kick.LABEL_T)
    ia = pp.ir_agreement or {}
    plain = ptp_policy_certificate(ia.get("certificate"), ia.get("boardCheck"), pp.tbands, "correct_shave") \
        if ia.get("certificate") is not None else view["shave"].get("certificate")
    view["shave"]["certificate"] = plain
    if form is not None:
        # cross19: the kick-form PTP's correctness is P-AF18's (`PTPKick.ptpKick_*`, lowerK), not the rotation circuit's
        # `correct_shave` (AF.lower). PTPscope20 prints it at the top level (`ptpKick_diag`) with the policy's instance
        # (`<policy>.correct_kick`), held to the checked policy; an older print names it in the kick block's status
        # (`ptpKick_run`); otherwise the row is derived
        printed = (ia.get("kick") or {}).get("certificateStatus")
        top, inst = ia.get("certificate"), ia.get("certificateInstance")
        if form[0] != "b2u":
            cert = "derived"
        elif inst is not None:
            cert = (top if top == "Shor.PTP.AF.PTPKick.ptpKick_diag" and ptp_policy_certificate(inst, ia.get("boardCheck"), pp.tbands,
                                                                            "correct_kick") == inst else "derived")
        else:
            cert = (PTP_KICK_CERTIFICATE if printed is None or str(printed).startswith("certified: " + PTP_KICK_CERTIFICATE)
                    else "derived")
        view["shave"]["certificate"] = cert
        # the rotation circuit's certificate, where the document names one (a PTPscope20 kick print names the kick's only)
        view["shave"]["certificatePlain"] = None if top in PTP_KICK_THEOREMS else plain
    # owner ruling 2026-12-13 (PREAUDIT m1): a named theorem bounding the peak by the printed Q labels it "Lean-certified upper
    # bound: Q <= X": the plain PTP's 3n (`shaved_card`), the kick-form PTP's 3n + 1 + |cat| + |car| (`ptpKick_peak`); a
    # measured synthesis ancilla is outside both bounds (derived), and `ptpKick_peak` excludes AF-B3 (f != .b3)
    if method not in CHANNEL_METHODS and (form is None or form[0] == "b2u"):
        thm = PTP_KICK_BOUND_THEOREM if form is not None else PTP_BOUND_THEOREM
        # PTPscope20: with a printed document the bound is granted only where its label names that theorem at this Q
        lab = ia.get("label") if ia else None
        q_bound = int(view["shave"]["qubits"])
        if lab is None or (lab.get("theorem") == thm and lab.get("lean_qubits") == q_bound
                           and str(lab.get("lean_qubits_status") or "").startswith("Lean-certified upper bound")):
            set_upper_bound(view["shave"], q_bound, thm)
        else:
            view["shave"]["qubitsStatus"] = "derived"
    return {"ptp": view}


#: PREAUDIT m1: the PhaseTripleProduct's bound theorems (Lean `AFRecords.ptpLabel`; P-AF18's `ptpKick_peak`, by hand)
PTP_BOUND_THEOREM = "Shor.PTP.AF.shaved_card"
PTP_KICK_CERTIFICATE = "Shor.PTP.AF.PTPKick.ptpKick_run"
PTP_KICK_THEOREMS = ("Shor.PTP.AF.PTPKick.ptpKick_run", "Shor.PTP.AF.PTPKick.ptpKick_ket", "Shor.PTP.AF.PTPKick.ptpKick_diag")
#: the shipped template's namespace: its theorems' subject is the dyadic template policy (cross19 / PTPscope20 #36)
PTP_TEMPLATE_NAMESPACE = "PTPPolicySubmission"
#: Owner ruling A' (2026-12-18): live main's behaviour is kept. The template path's board-check certificates read derived
#: (a DL19-era pilot print carries the same board check over a substituted policy: cross19 #2) until the owner moves this.
PTP_TEMPLATE_PATH_PINNED = False


def ptp_dyadic(tbands) -> bool:
    """Whether every interpolation point of the PTP bands is dyadic (0, +-2^k, or a fraction / infinity point): the
    template's subject (`allDyadic`); a non-dyadic table (e.g. the point 3) is outside the template's theorems."""
    for _th, _k, pts in tbands:
        for kind, v in pts:
            if kind == "int" and v != 0 and (abs(int(v)) & (abs(int(v)) - 1)) != 0:
                return False
    return True


def ptp_policy_certificate(name, board_check, tbands, suffix: str) -> str:
    """The printed policy-instance certificate `name` (`<policy>.correct_shave` / `.correct_kick`) as this row may carry
    it. The production path (B21, `PTPPolicyMain` -> `ptpMainWith PTPCell.shipped`): the board check is the template's
    `PTPPolicySubmission.check` on the submitted term (the general-kernel evidence, `point_rule.kernel_block`), and the
    certificate is the template's instance at that term, dyadic or not. A board check in a library namespace (the
    PTPscope20 pilot's `PolicySubmission.Policies.<P>.check`) is pilot coverage, not the production path: derived. With no
    board check (older prints) the template's names cover only its dyadic subject. Anything else: derived."""
    if not isinstance(name, str) or not name.endswith("." + suffix):
        return name if suffix == "correct_shave" and name == "Shor.PTP.AF.ptpCorrect" else "derived"
    ns = name[: -len(suffix) - 1]
    if isinstance(board_check, str):
        # The production executable specializes PTPCell.shipped at the submitted term. A library pilot
        # or a pin without the template's kernel check and exact ladder does not establish that identity.
        from .point_rule import PTP_CHECK, PTP_KERNEL_THEOREMS
        required = {*PTP_KERNEL_THEOREMS, name}
        if suffix == "correct_kick":
            required.update(("Shor.PTP.AF.PTPKick.board_diag", "Shor.PTP.AF.PTPKick.ptpKick_diag"))
        return name if (PTP_TEMPLATE_PATH_PINNED and board_check == PTP_CHECK and ns == PTP_TEMPLATE_NAMESPACE
                        and not ptp_dyadic(tbands)
                        and required <= pinned_theorems()) else "derived"
    return name if ns == PTP_TEMPLATE_NAMESPACE and ptp_dyadic(tbands) else "derived"
PTP_KICK_BOUND_THEOREM = "Shor.PTP.AF.PTPKick.ptpKick_peak"
UPPER_BOUND_STATUS = "lean-certified-upper-bound"


def set_upper_bound(block: Dict[str, Any], q: int, theorem: str) -> None:
    """The owner's label for a figure a named theorem bounds from above (peak <= Q): status `lean-certified-upper-bound`,
    the text "Lean-certified upper bound: Q <= X" with the theorem."""
    block.update(qubitsStatus=UPPER_BOUND_STATUS,
                 qubitsBound={"Q": int(q), "theorem": theorem,
                              "label": f"Lean-certified upper bound: Q \u2264 {int(q):,} ({theorem})"})


def check_request(*, boards=("pp",), measured=False, design=None, primitive=None, hybrid=None, full_primitive=None,
                  fallback=None, aqft=None, leaf=None, board_q=False) -> None:
    """Refuse, by its `R:shave-*` id, every option an AF row is not priced beside (raises `ValueError`)."""
    for board in boards:
        if board == "ptp":
            refuse("R:shave-ptp")
        if board not in BOARDS:
            raise ValueError(f"unknown board {board!r}")
    for given, rid in ((primitive, "R:shave-primitive"), (full_primitive, "R:shave-primitive"),
                       (None if leaf_method(leaf) else leaf, _leaf_rid(leaf)), (aqft, "R:shave-aqft"), (design, "R:shave-design")):
        if given:
            refuse(rid)
    if leaf_method(leaf) and fallback:
        refuse("R:shave-synthesis", "one method per rotation: a rotations leaf or a synthesis-only design, not both")
    if hybrid is not None and not is_af_hybrid(hybrid):
        raise ValueError("an ancilla-free row's HRS-PP-hybrid is the ancilla-free hybrid its own `.shave` document prints "
                         "(`hybrid=True`); a grow-mode hybrid census does not price it")
    if fallback:
        check_synthesis_design(fallback, measured=measured, hybrid=hybrid is not None)
    if board_q:
        refuse("R:shave-ptp")


class _ShaveNeed:
    """Stands where the engine expects a policy and only asks it for reserves (`layout_need`, `layout_qubits`,
    `expand_sites`): every reserve is 0. Equal keys, equal answers (the engine's caches key on the object)."""

    def __init__(self, lp, key):
        self.bands, self.name, self._key = lp.bands, f"shave:{lp.name}", ("shave", lp, key)

    def reserve_need(self, wx, wz):
        return (0, 0)

    def __eq__(self, other):
        return isinstance(other, _ShaveNeed) and self._key == other._key

    def __hash__(self):
        return hash(self._key)


def canonicalise(printed: Optional[Dict[str, Any]] = None, *, negation: Any = None, sliced: Any = None) -> Dict[str, Any]:
    """What an AF row canonicalises (BUILD_SCOPE §3.7): `{"negation": "scratch"}` when the document (or `negation`) declares the
    scratch negation, `{"adder": "sliced"}` when the bit-sliced adder is declared. The caller then prices, prints and
    archives the default for both; the returned record is the panel's `shave.canonicalised`."""
    out = {}
    if (printed or {}).get("negation") == "scratch" or negation is not None:
        out["negation"] = {"declared": "scratch", "priced": "oneQubit",
                           "why": "the ancilla-free lowering emits no Negate (classical sign tracking)"}
    if sliced is not None:
        out["adder"] = {"declared": "sliced", "priced": "legacy",
                        "why": "the ancilla-free lowering prices its own adds at their native slice widths"}
    return out


def overflow_of(printed: Any) -> Optional[str]:
    """The overflow mode a printed document selects: "shave", or None for the default (no key, or `.grow`)."""
    rec = printed.get(OVERFLOW_KEY) if isinstance(printed, dict) else None
    if rec is None:
        return None
    if rec == SHAVE and printed.get("schema") in SHAVE_DOCUMENT_SCHEMAS + (SHAVE_TREE_SCHEMA,):
        return SHAVE                  # ForShor's own `.shave` document (`AFTargets.shaveDocumentJson`): the mode as a string
    if not isinstance(rec, dict) or rec.get("schema") != OVERFLOW_SCHEMA or rec.get("mode") not in ("grow", SHAVE) \
            or (rec.get("mode") == SHAVE and rec.get("borrow") != "internal"):
        raise ValueError(f"unknown {OVERFLOW_KEY} record {rec!r}; expected {{'schema': {OVERFLOW_SCHEMA!r}, 'mode': 'shave', "
                         "'borrow': 'internal'}")
    return SHAVE if rec["mode"] == SHAVE else None


def _af_panel(provider, view, board, panel_args):
    from . import mapping, point_rule
    panel = mapping.panel_of(view, board=board, **panel_args)
    mirror = panel["verification"].get("stoMirror") or {}
    if mirror.get("harness") in (point_rule.HARNESS, point_rule.PTP_HARNESS):
        # The admission ladder includes the ordinary overflow widths. The priced
        # AF recursion instead follows the limbs and borrowed bits in the print.
        admission = point_rule.exact_ladder(provider.policy.to_json(), provider.n)
        if admission != mirror["kernel"]["exactLadder"]:
            raise ValueError("R:shave-binding: the admission ladder is not this policy's exact ladder")
        panel["shave"] = dict(panel["shave"], admissionLadder=admission)
    return panel


class ShavedProvider(pp_provider.PhaseProduct):
    """A band policy lowered shaved (`ofPolicyShaved`): every answer from the AF law, the engine as a library."""

    route = "shave"
    #: the a = -M route the document declares (`intake_v2.bind_shave_route`, COMPAT #24); A unless bound
    scaled_route = "A"
    # The pinned AF printer emits a driver record. The pricer verifies its exact role set,
    # allowance, lowerer and certificate; a tree never inherits the policy's peak proof.
    awaiting_proofs = ()

    def __init__(self, policy, *, currency: str = SHIPPED_CURRENCY, cfg: shave_law.Cfg = shave_law.SHIPPED,
                 canonicalised: Optional[Dict[str, Any]] = None, circuit: str = "j5", comparator: str = "scratch"):
        if isinstance(policy, pp_provider.PhaseProduct):
            raise TypeError("a ShavedProvider lowers a band policy, not another provider")
        if currency not in shave_law.CURRENCIES:
            raise ValueError(f"unknown currency {currency!r}")
        if circuit not in CIRCUITS or comparator not in COMPARATORS:
            raise ValueError(f"unknown full-board circuit {circuit!r} or comparator {comparator!r}")
        #: The full board's circuit (J5, the board's; the drop-in, reference only) and the comparator the submission's
        #: document prints (`scratch`: J5; `hybrid`: the AF hybrid, `hybrid(delta)`).
        self.circuit, self.comparator = circuit, comparator
        f = _full()
        self.f, self.fa = f, f.fa
        self.policy = policy
        self.lp = self.fa.to_l2q_full(policy, "exact")
        doc = policy.to_json()
        self.bands = shave_law.bands_of(doc)
        #: The policy's bands (widest first); `bands` is what the law walks: these, or a tree context (`ShavedTreeProvider`).
        self.policy_bands = self.bands
        for th, k, pts in self.bands:
            if (why := shave_law.shaveable_table(k, pts)) is not None:
                refuse("R:shave-table", f"band at threshold {th}: {why}")
        self.currency, self.cfg = currency, cfg
        self.canonicalised = dict(canonicalised or {})
        self.canonical_digest = shave_law.canonical_digest(self.bands)
        self.spec = self.fa.HEADLINE
        self.impl = self.spec.negate
        self._key = ("shave", self.lp, self.currency, tuple(self.cfg), self.circuit)
        self.holder = _ShaveNeed(self.lp, self._key[2:])
        self._coherent: Dict[float, dict] = {}
        self._hybrid: Dict[float, dict] = {}
        #: The AF hybrid's options (lane B, proved by hand): the Step 3 form and the approximate-CT cuts the document prints
        #: (`submitted_hybrid_step3`, `submitted_hybrid_approx_ct`); the defaults are the hybrid as built.
        self.hybrid_step3, self.hybrid_cuts = HYBRID_STEP3_DEFAULT, None
        #: The IR agreement of the printed `shave_ir` (`shave_ir.agreement`), set by the intake; None until checked.
        self.ir_agreement: Optional[Dict[str, Any]] = None
        self.n = self.fa.HERO_N
        self._tables = {th: band.table for (th, _k, _p), band in zip(self.bands, sorted(self.lp.bands, key=lambda b: -b.threshold))}

    # ---- identity
    def __eq__(self, other):
        return isinstance(other, ShavedProvider) and self._key == other._key

    def __hash__(self):
        return hash(self._key)

    def to_json(self):
        doc = self.policy.to_json()
        return {"mode": f"shave:{doc['mode']}", "bands": {"bands": doc["bands"], "overflow": SHAVE, "currency": self.currency,
                                                          "cfg": list(self.cfg)}}

    def _impl(self, impl):
        if impl != self.impl:
            raise ValueError(f"an ancilla-free row is priced with the template's one-qubit negation {self.impl!r}, not {impl!r}")

    # ---- reserves and peaks
    def reserve_need(self, a, b):
        return (0, 0)

    def qft_workspace_need(self, n):
        n = int(n)
        if n < 2:
            return (0, 0)
        left, right = n // 2, n - n // 2
        lx, lz = self.qft_workspace_need(left)
        rx, rz = self.qft_workspace_need(right)
        return (max(1, lx, rx), max(1, lz, rz))

    def pp(self, a, b):
        return TRANSIENT

    def peak_reserve(self, a, b, impl):
        self._impl(impl)
        return self.pp(a, b)

    def site_peak(self, a, b, impl):
        self._impl(impl)
        ppk = self.f.ppk
        a, b = int(a), int(b)
        if a == b:
            return self.pp(a, b)
        plan = ppk.default_plan(max(a, b), min(a, b))
        if plan is None:
            return self.pp(a, b)
        return ppk._split_peak(self.pp, plan[0], plan[1], max(a, b), min(a, b))

    def qft_peak(self, n, impl):
        self._impl(impl)
        ppk = self.f.ppk
        best, lo, hi = 0, int(n), int(n)
        for _ in range(int(n) + 1):
            best = max(best, ppk._qft_split_peak(self.pp, lo), ppk._qft_split_peak(self.pp, hi))
            if hi < 2:
                break
            lo, hi = lo // 2, (hi + 1) // 2
        return best

    def phase_peaks(self, yW, workW, scratchW, negate):
        self._impl(negate)
        sp = lambda a, b: self.site_peak(a, b, negate)
        qp = lambda n: self.qft_peak(n, negate)
        dW, wW, sW = int(yW), int(workW), int(scratchW)
        if self.circuit == "j5":
            # J5: every macro site is the AF square+strip site on the unextended registers (no extension bits, no
            # padding): TRANSIENT; the Step-3 comparator's 3 is the peak (`ReferencePeakAFStmt`).
            s = self.pp(0, 0)
            return [s, qp(wW), qp(dW + 1), s, 3, qp(sW), s, s]
        return [2 + sp(dW + 1, wW + 1), qp(wW), qp(dW + 1), 2 + sp(wW + 1, dW + 2), 3, qp(sW), 2 + sp(wW + 1, sW + 1),
                2 + sp(dW + 2, wW + 1)]

    # ---- costs
    def census(self, a, b, controlled) -> Counter:
        """The AF law's primitive counts of one signed phase product call on (a, b)."""
        return shave_law.call_child(int(a), int(b), True, True, self.bands, self.cfg, bool(controlled))

    def tcost(self, counts, currency: Optional[str] = None):
        base, rot, _ = shave_law.base_and_rotations(counts, currency or self.currency)
        return self.f.cc.TCost(base, rot)

    def call_cost(self, a, b, controlled, currency: Optional[str] = None):
        return self.tcost(self.census(a, b, controlled), currency)

    def qft_census(self, w) -> Tuple[Counter, Counter]:
        """(the twiddles' AF counts, the QFT's own gates {h, swap}) of one `qft(w)`."""
        from . import tree_overlay
        own, twiddles = Counter(), Counter()
        tree_overlay._qft_own(int(w), 1, own)
        self.fa._qft_twiddles(int(w), 1, twiddles)
        total = Counter()
        for (_, x, z), m in twiddles.items():
            for k, v in self.census(x, z, False).items():
                total[k] += m * v
        return total, own

    def _qft_own_cost(self, own):
        from qualtran.bloqs.basic_gates import Hadamard, TwoBitSwap
        return self.f.cc.callees_cost({Hadamard(): own["h"], TwoBitSwap(): own["swap"]})

    def qft_cost(self, w, spec, currency: Optional[str] = None):
        self._impl(spec.negate)
        twiddles, own = self.qft_census(w)
        return self._qft_own_cost(own) + self.tcost(twiddles, currency)

    def site_cost(self, site, negate, currency: Optional[str] = None):
        self._impl(negate)
        name, a, b = site
        if name == "qft":
            return self.qft_cost(a, self.spec, currency)
        if name in ("phase_product", "cphase_product"):
            return self.call_cost(a, b, name == "cphase_product", currency)
        if name in AF_USING:
            return self.tcost(self.site_census(site), currency)
        raise ValueError(f"no ancilla-free price for site {site!r}")

    def site_census(self, site) -> Counter:
        name, a, b = site
        if name == "qft":
            return self.qft_census(a)[0]
        if name in AF_USING:
            return self.using_census(a, b, name == AF_USING[1])
        return self.census(a, b, name == "cphase_product")

    def using_census(self, a, b, controlled) -> Counter:
        """One unsigned AF product on unextended registers (`AF.lowerPhaseProdUsingAF`): its compensation taps and the
        signed product (`shave_law.call_child` on unsigned operands)."""
        return shave_law.call_child(int(a), int(b), False, False, self.bands, self.cfg, bool(controlled))

    def expand_sites(self, raw_sites, doc, widths):
        """The plain sites of the run's circuit (`self.circuit`). J5 (`_expand_j5`): every `PhaseProdUsing` macro site as the
        square+strip leaves of its unextended registers. The drop-in (`_expand_dropin`) is below."""
        if self.circuit == "j5":
            return self._expand_j5(raw_sites)
        return self._expand_dropin(raw_sites, doc, widths)

    def _expand_j5(self, raw_sites):
        """`AF.fullBoardAF 1`: a macro site `(name, a, b)` (the engine's `phase_product` / `balanced_phase_product` and the
        controlled forms, at the GROWN widths a = x + 1, b = z + 1) becomes `AF.stripUsingGate 1` on (a - 1, b - 1): the
        unsigned AF products (`af_phase_product` / `af_cphase_product`) of `shave_law.strip_shape`. The QFT is unchanged
        (the lowerer's own QFT lowering, `shave_qft`)."""
        out: Counter = Counter()
        for s, k in raw_sites:
            name = s[0][len("balanced_"):] if s[0].startswith("balanced_") else s[0]
            if name == "qft":
                out[s] += k
                continue
            if name not in ("phase_product", "cphase_product"):
                raise ValueError(f"no J5 site for {s!r}")
            sub = AF_USING[name == "cphase_product"]
            for a, b, _sa, _sb in shave_law.strip_shape(int(s[1]) - 1, int(s[2]) - 1):
                out[(sub, a, b)] += k
        return tuple(sorted((key, int(v)) for key, v in out.items() if v))

    def _expand_dropin(self, raw_sites, doc, widths):
        """The plain sites of the drop-in: every balanced call split by the UNCONDITIONAL default plan (`Balanced.defaultPlan`),
        the circuit whose live peak the board's Q states (`policy_peak.site_peak`, padding 299 at Step 1). The engine's own
        expansion sizes a call's padding from the layout's reserves, which an AF row does not have (need 0), and would
        price the unpadded product beside a Q that pads it; so each call is expanded with capacities that always fit and
        the split is checked against `default_plan` (`_check_split`)."""
        sy = self.f.pr.sy
        if not any(s[0] in sy.BALANCED_TEMPLATES for s, _ in raw_sites):
            return raw_sites
        out: Counter = Counter()
        for s, k in raw_sites:
            if s[0] in sy.BALANCED_TEMPLATES:
                for sub, m in self.expand_balanced(s, doc):
                    out[sub] += k * m
            else:
                out[s] += k
        return tuple(sorted((key, int(v)) for key, v in out.items() if v))

    def expand_balanced(self, site, doc_id):
        name, xw, zw = site[0], int(site[1]), int(site[2])
        room = xw + zw
        subs = self.f.pr._expand_balanced(self.holder, (name, xw, zw, room, room), doc_id)
        self._check_split(xw, zw, subs)
        return subs

    def _check_split(self, xw, zw, subs):
        ppk = self.f.ppk
        L, s = max(xw, zw), min(xw, zw)
        plan = ppk.default_plan(L, s)
        want = Counter([(L, L)] if plan is None and xw == zw else
                       [(max(xw, zw), min(xw, zw))] if plan is None else
                       [(t, t) for _w, t in plan[0]] + [(plan[1], plan[1])])
        got = Counter()
        for (_n, a, b), m in subs:
            got[(max(a, b), min(a, b))] += m
        if got != want:
            raise AssertionError(f"the balanced call ({xw} x {zw}) expands to {dict(got)}, not the default plan's {dict(want)}")

    # ---- what the AF route does not offer yet
    def leaf_census(self, coherent, step, inst):
        refuse("R:shave-leaf-rotations")

    def standalone_schedule(self, eng, n):
        refuse("R:shave-primitive")

    # ---- the single product (the PhaseProduct board)
    def price_pp(self, n: int, delta: float) -> Dict[str, Any]:
        """One signed phase product on two n-bit operands: Q, T, R, eps, the strict convention and the other currency."""
        sc = self.f.sc
        c = self.census(n, n, False)
        out = {"n": int(n), "delta": float(delta), "counts": {k: int(c.get(k, 0)) for k in shave_law.KEYS}}
        for cur in (self.currency, OTHER_CURRENCY[self.currency]):
            base, rot, tof = shave_law.base_and_rotations(c, cur)
            t = sc.t_count({"t": 0, "toffoli": tof, "and": 0, "cswap": 0, "rotation": rot}, delta=float(delta))
            out[cur] = {"T": t["t_count"], "TBase": base, "rotations": rot, "tPerRotation": t["ts_per_rotation"],
                        "eps": t["rotation_eps"], "inPlaceToffoli": tof, "t_breakdown": t}
        main = out[self.currency]
        q = 2 * int(n) + self.pp(n, n)
        out.update(qubits=q, qubitsStrict=q + STRICT_EXTRA_QUBITS,
                   tStrict=main["T"] + STRICT_T_PER_TOFFOLI * main["inPlaceToffoli"])
        return out

    def walk(self, n: int):
        """The product's AF recursion by depth: `[(depth, kind, wx, wz, k, points, count, own counts)]`, a node's own counts
        being its counts less its children's signed products (its compensation taps stay with it)."""
        level = Counter({(int(n), int(n), True, True, self.bands): 1})
        out, depth = [], 0
        while level:
            nxt = Counter()
            for (wx, wz, sx, sz, ctx), m in sorted(level.items(), key=lambda kv: (-max(kv[0][:2]), repr(kv[0]))):
                here = shave_law.pp(wx, wz, sx, sz, ctx, self.cfg, False)
                ch = shave_law.children(wx, wz, sx, sz, ctx, self.cfg)
                if ch is None:
                    out.append((depth, "leaf", wx, wz, None, None, m, here, ctx))
                    continue
                k, pts, calls = ch
                kids = shave_law.node_plan(ctx, wx, wz)[2]
                own = Counter(here)
                for (cx, cz, csx, csz), kid in zip(calls, kids):
                    if cx and cz:
                        own.subtract(shave_law.pp(cx, cz, True, True, kid, self.cfg, False))
                        nxt[(cx, cz, True, True, kid)] += m
                out.append((depth, "node", wx, wz, k, pts, m, own, ctx))
            level, depth = nxt, depth + 1
        return out

    def band_index_at(self, wx, wz, ctx=None) -> int:
        """The band (policy order) a node on (wx, wz) runs: by threshold for the bands, the tree node's own for a tree."""
        ctx = self.bands if ctx is None else ctx
        if ctx and ctx[0] == shave_law.TREE:
            _t, pb, node = ctx
            if node != "bands":
                return node[1]
            ctx = pb
        n = max(wx, wz)
        return next(i for i, (th, _k, _p) in enumerate(ctx) if th <= n)

    def ladder(self, a: int, b: int):
        """`fullalg._ladder`'s entries along the widest call per depth of the AF recursion on (a, b)."""
        out, here = [], [(int(a), int(b), True, True, self.bands)]
        while True:
            rec = [(c, shave_law.children(*c[:4], c[4], self.cfg)) for c in here]
            rec = [(c, s) for c, s in rec if s is not None]
            if not rec:
                out.append({"W": max(max(c[0], c[1]) for c in here), "k": None, "table": "leaf", "digest": None})
                return out
            (wx, wz, _, _, ctx), (k, _pts, _calls) = max(rec, key=lambda cs: (max(cs[0][:2]), cs[0][0] + cs[0][1]))
            table = self.table_at(wx, wz, ctx)
            tid, dg = self.fa._table_id(table.name)
            out.append({"W": max(wx, wz), "k": k, "table": tid, "digest": dg})
            here = sorted({(cx, cz, True, True, kid) for (c, s) in rec
                           for (cx, cz, _x, _z), kid in zip(s[2], shave_law.node_plan(c[4], c[0], c[1])[2]) if cx and cz},
                          key=repr)

    def table_at(self, wx, wz, ctx=None):
        return self._tables[self.policy_bands[self.band_index_at(wx, wz, ctx)][0]]

    # ---- the whole run (the full order-finding board)
    def peak_windows(self, readout: str, delta: float = 0.01):
        """The full run's windows `[(name, transient, rotating)]`, the ones `phase_peaks` / `qft_peak` take the peak over,
        with whether a rotation runs in each: the multiplier's eight (`phase_peaks`' order), then the exponent IQFT
        (coherent) or the feed-forward phase on the recycled control (semiclassical, in the base, +0). The Step-3 window's
        gates are the template's own arithmetic; it rotates when that arithmetic has a rotation."""
        c = self.coherent(delta)
        w = c["widths"]
        dW, wW, sW, xW = w["yW"], w["workW"], w["scratchW"], w["xW"]
        peaks = self.phase_peaks(dW, wW, sW, self.impl)
        own_rot = sum(int(p["rotations"]) for p in c["parts"] if p["site"] == "own")
        qrot = lambda n: self.qft_census(n)[0].get("CP", 0) + self.qft_census(n)[0].get("CCP", 0) > 0
        site = lambda a, b, ctrl: sum(self.using_census(a, b, ctrl).get(k, 0) for k in ("CP", "CCP")) > 0
        rot = [site(dW, wW, True), qrot(wW), qrot(dW + 1), site(wW, dW + 1, False), own_rot > 0, qrot(sW),
               site(wW, sW, False), site(dW + 1, wW, True)]
        names = ["step1", "qftWork", "qftData", "step2", "step3", "qftScratch", "step4", "step5"]
        out = [[n, int(t), bool(r)] for n, t, r in zip(names, peaks, rot)]
        if readout == "coherent":
            out.append(["exponentQft", int(self.qft_peak(xW, self.impl)), qrot(xW)])
        else:
            out.append(["feedForward", 0, xW > 1])
        return out

    def mf_qubits(self, readout: str, delta: float = 0.01) -> int:
        """The full run's Q with a mixed-fallback rotation method (`mf_peak_extra` over `peak_windows`)."""
        c = self.coherent(delta)
        windows = self.peak_windows(readout, delta)
        base = c["peak_base_registers"] - (c["widths"]["xW"] - 1 if readout == "semiclassical" else 0)
        rs = base + max(t for _n, t, _r in windows)
        want = c["qubits_peak"] if readout == "coherent" else 1 + c["peak_base_registers"] - c["widths"]["xW"] + \
            max(self.phase_peaks(c["widths"]["yW"], c["widths"]["workW"], c["widths"]["scratchW"], self.impl))
        if rs != want:
            raise AssertionError(f"the windows give {rs}, and the run's Ross-Selinger Q is {want}")
        return base + mf_peak_extra(windows)

    def coherent(self, delta):
        delta = float(delta)
        if delta not in self._coherent:
            self._coherent[delta] = _shave_coherent(self, delta)
        return self._coherent[delta]

    def set_hybrid(self, *, step3: Optional[str] = None, cuts=None) -> None:
        """The AF hybrid's options: `step3` `borrowed_helper` (as built, also None) or `flag_carry` (B1); `cuts` a compiled
        `forshor.hybrid-approx-ct/v2` object or `hybrid_census.Cutoffs` (B2), None for exact CT. Raises ValueError."""
        from . import hybrid_census as hc
        step3 = step3 or HYBRID_STEP3_DEFAULT
        if step3 not in hc.STEP3_FORMS:
            raise ValueError(f"unknown hybrid Step 3 form {step3!r} (known: {list(hc.STEP3_FORMS)})")
        if cuts is not None and not isinstance(cuts, hc.Cutoffs):
            cuts = hc.Cutoffs.from_json(cuts)
        self.hybrid_step3, self.hybrid_cuts = step3, (cuts if cuts is not None and cuts.any else None)
        self._hybrid = {}

    @property
    def hybrid_variant(self) -> str:
        """`plain` (the hybrid as built), `flag` (the flag-carry Step 3) or `cut` (approximate-CT cuts, either Step 3)."""
        return "cut" if self.hybrid_cuts is not None else "flag" if self.hybrid_step3 == "flag_carry" else "plain"

    def hybrid(self, delta, readout: str = "semiclassical"):
        """The ancilla-free HRS-PP-hybrid's run (`_shave_hybrid`), measured or coherent, in `comparator_overlay.project`'s
        keys."""
        key = (float(delta), readout, self.hybrid_step3, self.hybrid_cuts)
        if key not in self._hybrid:
            self._hybrid[key] = _shave_hybrid(self, float(delta), readout)
        return self._hybrid[key]

    def _pp_agreement(self, *, kicked: bool = False):
        """Project only product evidence. The run certificate and status never describe a PP panel."""
        from . import shave_ir
        ia = self.ir_agreement
        if not ia:
            return ia
        tree = ia.get("schema") == shave_ir.TREE_DOCUMENT_SCHEMA
        cert = ia.get("ppSubviewCertificate" if tree else "ppCertificate")
        if kicked:
            from . import shave_kick_scoped
            block = (ia.get("kickDocument") or {}).get("shave_kick") or {}
            proof = shave_kick_scoped.PP_KICK_CERTIFICATE
            if block.get("certificate") != proof or cert != proof["status"] + " (the kicked product; shave_kick.certificate)":
                cert = None
        else:
            lowerer = shave_ir.TREE_LOWERER if tree else shave_ir.LOWERER
            ready = "Shor.AF.treePlan_ready" if tree else "Shor.AF.signedPlan_ready, Shor.AF.cSignedPlan_ready"
            if cert != f"{lowerer} (ready: {ready}; 2n: {lowerer}_signedPhaseProductQubits)":
                cert = None
        record = {k: ia[k] for k in ("verified", "irCensusAgrees", "route", "schema", "claim", "templates", "roots",
                                    "sampled", "record", "ppSignedProductLeaf") if k in ia}
        return dict(record, board="pp", certificate=cert, ppCertificate=cert)

    def shave_block(self, board: str, *, delta: float, priced: Dict[str, Any]) -> Dict[str, Any]:
        """The panel's `shave` block: what was priced and under which convention (C §2.4, §5.1)."""
        holds = holds_clean("pp" if board == "pp" else self.circuit)
        agreement = self.ir_agreement
        if board == "pp":
            agreement = self._pp_agreement()
        elif agreement and "ppSubviewCertificate" in agreement:
            # Keep the full panel's original agreement byte-for-byte.
            agreement = {k: v for k, v in agreement.items() if k != "ppSubviewCertificate"}
        return {"rule": RULE, "mode": SHAVE, "borrow": "internal", "currency": self.currency,
                "currencyText": ("Q and T are counted on the same lowered circuit: Toffoli-level Cuccaro halves with diagonal taps, "
                                 "a borrowed carry, a CPhase-grid leaf, and no Negate or AddScaled"),
                "construction": {"children": self.cfg.child, "controlledTaps": self.cfg.cmode, "tapMerging": self.cfg.merge},
                "qubitConvention": "board", "qubits": priced["qubits"], "qubitsStrict": priced["qubits"] + STRICT_EXTRA_QUBITS,
                "qubitsStrictRule": STRICT_RULE,
                "tStrict": priced["tStrict"], "tStrictRule": "T + 3 per in-place Toffoli (7-T Toffolis) at the same Q",
                "inPlaceToffoli": priced["inPlaceToffoli"], "rotations": priced["rotations"], "eps": priced["eps"],
                "otherCurrency": priced["other"],
                "holdsClean": holds, "label": LABEL_BASE[bool(holds)],
                "canonicalDigest": self.canonical_digest, "canonicalised": dict(self.canonicalised),
                "irAgreement": agreement, "certificate": (agreement or {}).get("certificate"),
                "proofs": {board: proof_record(self.proof_board(board), priced["qubits"], self.n)}}

    def proof_board(self, board: str) -> str:
        return board

    def pp_view(self, n, delta, title, *, leaf=None, delta_key=None, shell_leaf=False, af_kick=None, **options):
        from . import shave_view
        view = shave_view.pp_view(self, n, delta, title, **options)
        if af_kick:
            # K4: a kick form on the PhaseProduct board (Lean `ppKick`); the printed `shave_kick` is held to it
            from . import shave_kick_scoped as sks
            decl = sks.pp_decl(af_kick.get("primitive"), af_kick.get("leaf"))
            if decl is not None:
                printed = ((self.ir_agreement or {}).get("kickDocument") or {}).get("shave_kick")
                view["afKick"] = sks.pp_block(self, n, decl, delta_key=delta_key or SHAVE_DELTA, printed=printed)
                agreement = self._pp_agreement(kicked=True)
                view["shave"].update(irAgreement=agreement, certificate=(agreement or {}).get("certificate"))
                finalize_block(view["shave"], circuit="pp", qubits_rs=view["qubits"])
                k = view["afKick"]
                view["shave"].update(qubits=k["qubits"], qubitsStrict=k["qubitsStrict"], qubitsStatus="derived",
                                     tStrict=k["rankedT"] + k["params"]["sites"], tStrictRule="T + 1 per site kick",
                                     label=k["label"], kick={"form": k["form"], "params": k["params"],
                                                             "certificate": k["certificate"]})
                return view
        method = None
        if leaf is not None:
            method = leaf_method(leaf)
            if method is None:
                refuse(_leaf_rid(leaf))
            # the product's every rotation is a phase-product rotation, and its one window rotates: 2n + 1 under a channel
            # method, 2n direct
            win = [["product", TRANSIENT, True]]
            view["leaf"] = mf_leaf_block(base_T=view["T"], base_qubits=view["qubits"],
                                         rotations=int(view["gate_counts"]["rotation"]),
                                         mf_rotations=int(view["gate_counts"]["rotation"]), delta_key=delta_key,
                                         rs_rate=view["t_breakdown"]["ts_per_rotation"],
                                         rs_eps=view["t_breakdown"]["rotation_eps"],
                                         qubits=window_q(view["qubits"], win, method), method=method)
            view["shave"]["rsMf"] = {"qubitsMixedFallback": window_q(view["qubits"], win, "mixed_fallback"),
                                     "priced": method, "qubitsStatusRule": LEAF_QUBITS_STATUS}
            view["shave"]["qubits"] = view["leaf"]["qubits"]          # the ranked Q of the row's synthesis
            view["shave"]["tStrict"] = view["leaf"]["rankedT"] + STRICT_T_PER_TOFFOLI * view["shave"]["inPlaceToffoli"]
        finalize_block(view["shave"], circuit="pp", method=method, qubits_rs=view["qubits"])
        ia = self.ir_agreement or {}
        if shell_leaf or ia.get("ppSignedProductLeaf") is not None:          # upstream #101
            from . import shave_signed_product
            ch = shave_signed_product.product_top(self, n) if shell_leaf else None
            if ia and (why := shave_signed_product.check_printed(ia.get("ppSignedProductLeaf"), ch, "pp_qubit_label")):
                raise ValueError(why)
            if ch is not None:
                shave_signed_product.apply(view, ch, board="pp")
        return view

    def full_view(self, n, delta, delta_key, title, **hooks):
        from . import shave_view
        return shave_view.full_view(self, n, delta, delta_key, title, **hooks)

    def panel(self, view, *, board, **panel_args):
        return _af_panel(self, view, board, panel_args)

    def kick_price(self, board: str, form: str, *, readout: str = "semiclassical", delta_key: str = SHAVE_DELTA,
                   **kw) -> Dict[str, Any]:
        """This row in an ancilla-free kick form (`shave_kick`, COMPAT A6 / K4): `form` from `shave_kick.form_of`, on the
        PhaseProduct board or on the full board's circuit (J5, or the AF hybrid with the hybrid comparator). Pricing only:
        admission stays `R:shave-primitive` / `R:shave-leaf` until ForShor's kick lowerer, rules and printer ship (K1-K3)."""
        from . import shave_kick
        if board == "pp":
            return shave_kick.price_pp(self.bands, self.n, form, delta_key=delta_key, **kw)
        if board != "full":
            raise ValueError(f"unknown board {board!r}")
        return shave_kick.price_full(self, "hybrid" if self.comparator == "hybrid" else "j5", readout, form,
                                     delta_key=delta_key, **kw)


# ---------------------------------------------------------------------------------------------- trees

class ShavedTreeProvider(ShavedProvider):
    """A tree submission lowered ancilla-free (`PhaseProductLowerer.ofTreeShaved P t`, P-AF4 / P-AF10): the band policy's
    AF law with the tree choosing each node's band and each point's subtree (`shave_law.tree_context`). Both boards
    identify that program by its canonical bands and ordered branches, not by the palette alone."""

    def __init__(self, policy, tree, *, raw: Optional[Dict[str, Any]] = None, **kw):
        super().__init__(policy, **kw)
        import hashlib
        import json as _json
        self.tree = shave_law.freeze_tree(tree)
        self.tree_ir_digest = None
        self.raw = raw
        self.bands = shave_law.tree_context(self.policy_bands, self.tree)
        self.canonical_digest = hashlib.sha256(_json.dumps(
            {"bands": self.canonical_digest, "tree": self.tree}, separators=(",", ":")).encode()).hexdigest()
        self._key = self._key + (self.tree,)
        self.holder = _ShaveNeed(self.lp, self._key[2:])

    @classmethod
    def of_raw(cls, raw: Dict[str, Any], **kw) -> "ShavedTreeProvider":
        """From a tree submission's record (`tree_route`: `bands` with points and ops, the flattened `tree`)."""
        from . import tree_overlay
        return cls(tree_overlay.policy_of(raw), tree_overlay.parse_tree(raw["tree"]), raw=raw, **kw)

    def __eq__(self, other):
        return isinstance(other, ShavedTreeProvider) and self._key == other._key

    def __hash__(self):
        return hash(self._key)

    def to_json(self):
        out = super().to_json()
        out["mode"] = out["mode"].replace("shave:", "shave-tree:")
        out["bands"]["tree"] = _tree_json(self.tree)
        return out

    def proof_board(self, board: str) -> str:
        return {"pp": "pp-tree", "full": "full-tree", "hybrid": "hybrid-tree", "quotient": "quotient-tree"}.get(board, board)

    def panel(self, view, *, board, **panel_args):
        panel = super().panel(view, board=board, **panel_args)
        if self.tree_ir_digest is not None:
            # The widest leaf may be an early exit on only one branch.
            leaves = Counter()
            for depth, kind, wx, wz, _, _, calls, _, _ in self.walk(self.n):
                if kind == "leaf":
                    leaves[depth, max(wx, wz)] += calls
            tree = {"program": _tree_json(self.tree), "irSha256": self.tree_ir_digest,
                    "leaves": [[depth, width, calls] for (depth, width), calls in sorted(leaves.items())]}
            panel["shave"] = dict(panel["shave"], tree=tree)
        return panel

    def full_view(self, n, delta, delta_key, title, **hooks):
        # the full board the tree's document prints (`full_board`): J5 or the AF hybrid through `ofTreeShaved`; a document
        # that prints it refused (DL10's hybrid tree: no tree form then) is refused with Lean's reason
        fb = (self.ir_agreement or {}).get("fullBoard") or {}
        if "refused" in fb:
            refuse("R:shave-tree", fb["refused"])
        return super().full_view(n, delta, delta_key, title, **hooks)


def _tree_json(node):
    return node if node in ("leaf", "bands") else ["node", node[1], [_tree_json(k) for k in node[2]]]


# ---------------------------------------------------------------------------------------------- the PhaseTripleProduct board

#: The PhaseProduct policy that lowers a PhaseTripleProduct row's slices (the controlled AF phase products of PT1-PT3,
#: `PTP.AF.opLow L` with `L = ofPolicyShaved Pp`): ForShor fixes it to the AF-tuned reference `AfPp2048`
#: (`PTPPolicySubmission.shavePP := AfPp2048.policy.policy`, printed as `pp_lowerer`); `shave_ir.ptp_agreement_printed` refuses
#: a document whose slices are lowered by anything else.
PTP_SLICE_POLICY = {"name": "AfPp2048", "mode": "PhaseProduct", "bands": [
    {"threshold": 1025, "k": 4, "point_order": ["0", "inf", "1", "-1", "2", "1/2", "-1/2"]},
    {"threshold": 74, "k": 3, "point_order": ["0", "inf", "1", "-1", "1/2"]},
    {"threshold": 44, "k": 2, "point_order": ["0", "inf", "1"]}]}
MODEL_PTP = dict(MODEL_PP, id=RULE.replace("site", "site-ptp"), board="ptp",
                 leaf="Toffoli-free CNOT-conjugated grid (wx wy wz + wx wz + wy wz CPhase, 2 wx wy CNOT)",
                 children="per point: x, y, z departures, each overflow bit a controlled AF phase product of the other two "
                          "(the slices, lowered by PTP_SLICE_POLICY), then the child on the three residues (sign flags)",
                 qubits="operand registers only: Q = 3n under the board convention (Toffoli 0 qubits)")


class ShavedPTPProvider:
    """A PhaseTripleProduct policy lowered ancilla-free (`PTP.AF.lower Pt (ofPolicyShaved Pp)`, P-AF6): every answer from the AF
    PTP law (`shave_law.ptp`). Not a `pp_provider.PhaseProduct`: the PhaseTripleProduct board is priced by its own view."""

    route = "shave"
    board = "ptp"

    def __init__(self, policy, *, slice_policy: Optional[Dict[str, Any]] = None, currency: str = SHIPPED_CURRENCY,
                 cfg: shave_law.Cfg = shave_law.SHIPPED, canonicalised: Optional[Dict[str, Any]] = None):
        if currency not in shave_law.CURRENCIES:
            raise ValueError(f"unknown currency {currency!r}")
        f = _full()
        self.f, self.fa = f, f.fa
        self.policy = policy
        doc = policy.to_json()
        self.tbands = shave_law.ptp_bands_of(doc)
        for th, k, pts in self.tbands:
            if (why := shave_law.ptp_shaveable_table(k, pts)) is not None:
                refuse("R:shave-table", f"band at threshold {th}: {why}")
        self.slice_policy = slice_policy or PTP_SLICE_POLICY
        self.pbands = shave_law.bands_of(self.slice_policy)
        self.currency, self.cfg = currency, cfg
        self.canonicalised = dict(canonicalised or {})
        self.canonical_digest = shave_law.canonical_digest(self.tbands)
        self.slice_digest = shave_law.canonical_digest(self.pbands)
        self.ir_agreement: Optional[Dict[str, Any]] = None
        self.n = self.fa.HERO_N
        self._key = ("shave-ptp", self.tbands, self.pbands, currency, tuple(cfg))

    def __eq__(self, other):
        return isinstance(other, ShavedPTPProvider) and self._key == other._key

    def __hash__(self):
        return hash(self._key)

    def to_json(self):
        doc = self.policy.to_json()
        return {"mode": f"shave:{doc['mode']}", "bands": {"bands": doc["bands"], "overflow": SHAVE, "currency": self.currency,
                                                          "cfg": list(self.cfg), "slices": self.slice_digest}}

    def census(self, n) -> Counter:
        return shave_law.ptp(int(n), int(n), int(n), True, True, True, self.tbands, self.pbands, self.cfg)

    def price_ptp(self, n: int, delta: float) -> Dict[str, Any]:
        sc = self.f.sc
        c = self.census(n)
        out = {"n": int(n), "delta": float(delta), "counts": {k: int(c.get(k, 0)) for k in shave_law.KEYS}}
        for cur in (self.currency, OTHER_CURRENCY[self.currency]):
            base, rot, tof = shave_law.base_and_rotations(c, cur)
            t = sc.t_count({"t": 0, "toffoli": tof, "and": 0, "cswap": 0, "rotation": rot}, delta=float(delta))
            out[cur] = {"T": t["t_count"], "TBase": base, "rotations": rot, "tPerRotation": t["ts_per_rotation"],
                        "eps": t["rotation_eps"], "inPlaceToffoli": tof, "t_breakdown": t}
        main = out[self.currency]
        q = 3 * int(n)
        out.update(qubits=q, qubitsStrict=q + STRICT_EXTRA_QUBITS,
                   tStrict=main["T"] + STRICT_T_PER_TOFFOLI * main["inPlaceToffoli"])
        return out

    def walk(self, n: int):
        """The PTP recursion by depth: `[(depth, kind, w, k, count, own counts)]` (a node's own counts exclude its child PTPs)."""
        level = Counter({(int(n), int(n), int(n), True, True, True): 1})
        out, depth = [], 0
        while level:
            nxt = Counter()
            for call, m in sorted(level.items(), key=lambda kv: (-max(kv[0][:3]), kv[0])):
                here = shave_law.ptp(*call, self.tbands, self.pbands, self.cfg)
                ch = shave_law.ptp_children(*call, self.tbands, self.cfg)
                if ch is None:
                    out.append((depth, "leaf", max(call[:3]), None, m, here))
                    continue
                own = Counter(here)
                for child in ch[2]:
                    if 0 not in child[:3]:
                        own.subtract(shave_law.ptp(*child, self.tbands, self.pbands, self.cfg))
                        nxt[child] += m
                out.append((depth, "node", max(call[:3]), ch[0], m, own))
            level, depth = nxt, depth + 1
        return out

    def shave_block(self, priced: Dict[str, Any]) -> Dict[str, Any]:
        return {"rule": MODEL_PTP["id"], "mode": SHAVE, "borrow": "internal", "currency": self.currency,
                "currencyText": ("Q and T are counted on the same lowered circuit: Toffoli-level Cuccaro halves, controlled "
                                 "ancilla-free phase-product slices, a Toffoli-free CNOT-conjugated leaf, no arithmetic ancilla"),
                "construction": {"children": "U (PTP, sign flags); S (slices)", "controlledTaps": self.cfg.cmode,
                                 "tapMerging": self.cfg.merge},
                "slicePolicy": {"name": self.slice_policy.get("name"), "canonicalDigest": self.slice_digest,
                                "lowerer": "Shor.PhaseProductLowerer.ofPolicyShaved PolicySubmission.Policies.AfPp2048.policy.policy"},
                "qubitConvention": "board", "qubits": priced["qubits"], "qubitsStrict": priced["qubitsStrict"],
                "qubitsStrictRule": STRICT_RULE,
                "tStrict": priced["tStrict"], "tStrictRule": "T + 3 per in-place Toffoli (7-T Toffolis) at the same Q",
                "inPlaceToffoli": priced[self.currency]["inPlaceToffoli"], "rotations": priced[self.currency]["rotations"],
                "eps": priced[self.currency]["eps"],
                "otherCurrency": {"currency": OTHER_CURRENCY[self.currency],
                                  **{k: priced[OTHER_CURRENCY[self.currency]][k] for k in ("T", "rotations", "tPerRotation")}},
                "holdsClean": [], "label": "ancilla-free", "canonicalDigest": self.canonical_digest,
                "canonicalised": dict(self.canonicalised), "irAgreement": self.ir_agreement,
                "certificate": (self.ir_agreement or {}).get("certificate"),
                "proofs": {"ptp": proof_record("ptp", priced["qubits"], self.n)}}

    def ptp_view(self, n, delta, title):
        from . import shave_view
        return shave_view.ptp_view(self, n, delta, title)

    def panel(self, view, *, board, **panel_args):
        return _af_panel(self, view, board, panel_args)


def of(policy, overflow: Optional[str] = None, **kw) -> pp_provider.PhaseProduct:
    """`pp_provider.of` with the overflow selector: `.shave` lowers the band policy shaved."""
    if overflow == SHAVE:
        return policy if isinstance(policy, ShavedProvider) else ShavedProvider(policy, **kw)
    if overflow not in (None, "grow"):
        raise ValueError(f"unknown overflow mode {overflow!r}")
    return pp_provider.of(policy)


# ---------------------------------------------------------------------------------------------- the run


def _main_shape(pp: ShavedProvider, core) -> Tuple[int, int]:
    """`fullalg.main_shape` over this provider's expansion: the widest product Step 2 ((work+1) x (data+2)) runs at."""
    w = dict(core.widths)
    a, b = w["workW"] + 1, w["yW"] + 2
    for site, _ in core.raw_sites:
        if site[0] in ("phase_product", "balanced_phase_product") and (site[1], site[2]) == (a, b):
            subs = [s_ for s_, _ in pp.expand_sites(((site, 1),), core.balanced_doc, core.widths)
                    if s_[0] in ("phase_product", AF_USING[0])]
            if subs:
                top = max(subs, key=lambda s_: (max(s_[1], s_[2]), s_[1] + s_[2]))
                return top[1], top[2]
    return a, b


def _shave_coherent(pp: ShavedProvider, delta: float) -> dict:
    import json
    f, fa = pp.f, pp.fa
    cc, sc, pr = f.cc, f.sc, f.pr
    N = fa.HERO_N
    core = fa.core(N)
    widths = dict(core.widths)
    own_core = f.attrs.evolve(core, policy=pp.lp, convention=pp.spec, raw_sites=())
    own = cc.split(own_core)
    sites = pp.expand_sites(core.raw_sites, core.balanced_doc, core.widths)
    total, census, qft_own = own, Counter(), Counter()
    other = cc.TCost(own.base, own.rot)
    for sub, m in sites:
        total = total + pp.site_cost(sub, pp.impl).scale(m)
        other = other + pp.site_cost(sub, pp.impl, OTHER_CURRENCY[pp.currency]).scale(m)
        for k, v in pp.site_census(sub).items():
            census[k] += m * v
        if sub[0] == "qft":
            from . import tree_overlay
            tree_overlay._qft_own(sub[1], m, qft_own)
    R = int(total.rot)
    tpr = sc.ts_per_rotation(delta, R) if R else 0.0
    parts, site_sum = [], cc.ZERO
    for site, k in core.raw_sites:
        name, a = site[0], site[1]
        b = site[2] if name != "qft" else 0
        subs = pp.expand_sites(((site, 1),), core.balanced_doc, core.widths)
        s_ = cc.ZERO
        for sub, m in subs:
            s_ = s_ + pp.site_cost(sub, pp.impl).scale(m)
        s_ = s_.scale(k)
        site_sum = site_sum + s_
        Rx, Rz = pp.qft_workspace_need(a) if name == "qft" else pp.reserve_need(a, b)
        widest = max(subs, key=lambda sm: (max(sm[0][1], sm[0][2]), sm[0][1] + sm[0][2]))[0]
        parts.append({"part": fa._site_label((name, a, b), widths), "site": name, "xw": a, "zw": b, "count": k,
                      "T": s_.base + s_.rot * tpr, "rotations": s_.rot, "lean_static_qubits": a + b + Rx + Rz,
                      "reserve": [Rx, Rz],
                      "balanced_into": ([{"site": s2[0], "xw": s2[1], "zw": s2[2], "count": m} for s2, m in subs]
                                        if name.startswith("balanced_") else None),
                      "ladder": pp.ladder(widest[1], widest[2]) if widest[0] != "qft" else None})
    own_part = cc.TCost(total.base - site_sum.base, total.rot - site_sum.rot)
    if (own_part.base, own_part.rot) != (own.base, own.rot):
        raise AssertionError(f"the run's parts do not add up: own arithmetic {own_part} by difference, {own} by its census")
    parts.append({"part": "the template's own arithmetic (Step 3 and Step 4 adders, negates; Clifford gates)",
                  "site": "own", "xw": None, "zw": None, "count": 1, "T": own.base + own.rot * tpr,
                  "rotations": own.rot, "lean_static_qubits": None, "reserve": None, "balanced_into": None, "ladder": None})
    T = total.base + total.rot * tpr
    for r in parts:
        r["share"] = r["T"] / T if T else 0.0
    xW, dW, wW, sW = widths["xW"], widths["yW"], widths["workW"], widths["scratchW"]
    phases = pp.phase_peaks(dW, wW, sW, pp.impl)
    peak_extra = max(max(phases) if 0 < xW else 0, pp.qft_peak(xW, pp.impl))
    base_registers = xW + (dW + 1) + wW + sW + 1
    layout = fa.layout(pp.holder, widths)
    g = dict(fa._gate_counts(own_core))
    from . import tree_overlay
    from qualtran.bloqs.basic_gates import Hadamard, TwoBitSwap
    for bloq, m in ((Hadamard(), qft_own["h"]), (TwoBitSwap(), qft_own["swap"])):
        for key, v in tree_overlay._bloq_counts(bloq).items():
            g[key] = g.get(key, 0) + m * v
    tof = census["TOF"] + 2 * census["CCP"]
    g["toffoli"] += tof
    g["rotation"] += R - int(own.rot)
    g["cnot"] += census["CNOT"] + 2 * census["CP"]
    g["clifford"] += census["CNOT"] + 2 * census["CP"]
    other_R = int(other.rot)
    other_tpr = sc.ts_per_rotation(delta, other_R) if other_R else 0.0
    main = pp.ladder(*_main_shape(pp, core))
    tier = lambda t, r, label: {"T": t.base + t.rot * r, "T_base": int(t.base), "rotations": int(t.rot), "T_per_rotation": r,
                                "eps": sc.rotation_eps(delta, t.rot) if t.rot else None, "label": label}
    lean = total if pp.currency == "lean" else other
    merged = other if pp.currency == "lean" else total
    lean_tpr, merged_tpr = (tpr, other_tpr) if pp.currency == "lean" else (other_tpr, tpr)
    checks = {"literal_lean": tier(lean, lean_tpr, "the same ancilla-free circuit in ForShor's literal LowGate currency "
                                                   "(CPhase = 3 Phase + 2 CNOT): a cross-check, not the score"),
              "lean_grid_leaf": tier(merged, merged_tpr, "the same ancilla-free circuit in the phase-polynomial (merged) "
                                                         "currency: a cross-check, not the score"),
              "forshor_scan_ir": {**tier(total, tpr, "the ancilla-free lowering has no scanned-width tier: its widths are "
                                                     "native at every call; this repeats the score"),
                                  "qubits": layout["total"],
                                  "ladder_str": " -> ".join(f"{x['W']}:{x['k'] or 'leaf'}" for x in main)}}
    used = {}
    for p in parts:
        for x in p["ladder"] or ():
            if x["k"]:
                used.setdefault(x["table"], None)
    model = MODEL_FULL if pp.circuit == "j5" else MODEL_FULL_DROPIN
    out = {"n": N, "delta": delta, "model": model["id"], "circuit": pp.circuit, "width_rule": "exact", "negate": pp.impl, "T": T,
           "T_base": int(total.base), "rotations": R, "T_per_rotation": tpr, "eps": sc.rotation_eps(delta, R) if R else None,
           "toffoli": g["and"] + g["toffoli"] + g["cswap"], "cnot": g["cnot"], "clifford": g["clifford"], "gate_counts": g,
           "qubits": layout["total"], "layout": layout, "qubits_layout": layout["total"],
           "qubits_peak": base_registers + peak_extra, "peak_base_registers": base_registers, "peak_extra": peak_extra,
           "phase_peaks": phases, "widths": widths, "parts": parts, "cross_checks": checks,
           "lean_grid_leaf_T": checks["lean_grid_leaf"]["T"], "literal_lean_T": checks["literal_lean"]["T"],
           "ladder_str": " -> ".join(f"{x['W']}:{x['k'] or 'leaf'}" for x in main),
           "label": " + ".join(used) or "leaf",
           "main_label": " + ".join(dict.fromkeys(x["table"] for x in main if x["k"])) or "leaf",
           "work_width": widths["workW"], "m_bits": fa.precision_m(N).bit_length(), "precision_rule": fa.precision_rule(N),
           "census_trust": ("the ancilla-free gate law (shave_law) at every call of the run (J5: the square+strip "
                            "leaves of every macro site); the template's own arithmetic from the engine; the printed IR's "
                            "shave_using / shave_qft are counted against it at verification (shave_ir)"),
           "trial_count": fa.trial_count_2048(), "end_to_end": fa.trial_count_2048() * T, "route": "shave",
           "shaveCensus": {k: int(census[k]) for k in shave_law.KEYS}, "inPlaceToffoli": int(tof),
           "otherCurrency": {"currency": OTHER_CURRENCY[pp.currency], "T": other.base + other.rot * other_tpr,
                             "rotations": other_R, "tPerRotation": other_tpr}}
    return json.loads(json.dumps(out))



# ---------------------------------------------------------------------------------------------- the AF hybrid

#: The ancilla-free hybrid's slots and what each becomes under `Hybrid.AFProvider.afProvider` (`HRSHybrid/ShaveTemplates`):
#: the products `shave_unsigned` / `shave_cunsigned` on the unextended registers, the transforms `shave_ct` (a = 1) and
#: `shave_ct_scaled` (a = -M, the same census).
HYBRID_PRODUCTS = ("phase_product", "cphase_product")
HYBRID_TRANSFORMS = ("qft", "scaled_qft")
#: The hybrid's Step 3 as built (lane B1 adds `flag_carry`).
HYBRID_STEP3_DEFAULT = "borrowed_helper"
#: Lane B2's per-round cut allowance (`Hybrid.AFCut.cutAllowanceW a flag d w`, printed in `cut_ledger.formula`).
CUT_LEDGER_FORMULA = ("cut(t1,w) + 2 cut(t2,d+1) + {wide} ct(d+2,wide) + 2 ct(d+1,carry) + 4 ct(d+1,accum) + 2 ct(w,low) + "
                      "cut(t5,w); cut = ctBound (truncated, leading_bit) or truncBound (classic); per round")


#: Lean's `R:shave-hybrid` ledger message (lane B, `ShaveCutTemplates.cutLedgerRefusal`; the `.shave` executables print it
#: and exit 3), word for word, so a refusal at pricing and one from the executable read the same.
CUT_LEDGER_REFUSAL = ("submittedOverflow := .shave: the approximate-CT cut ledger {floor}+ (= {rounds} rounds x cutAllowanceW "
                      "{num}/{den}) does not fit the pool 1/200 at delta 1e-2 (R:shave-hybrid, "
                      "Shor.IR.HRSHybrid.Shave.cutLedgerFits): no synthesis budget is left. Use larger cutoffs, or remove the cuts.")


def cut_ledger_refusal(per, rounds: int) -> str:
    import math
    return CUT_LEDGER_REFUSAL.format(floor=math.floor(rounds * per), rounds=rounds, num=per.numerator, den=per.denominator)


#: The PhaseTripleProduct board ranks `submittedOverflow := .shave` with `submittedPrimitive := .adaptiveB3` (the AF-B3
#: kick form, `shave_kick.price_ptp`). Its T is an expected count, ranked as one: the row states `rankedTKind`
#: `expectedAdaptive`, so whatever reads `rankedT` knows which kind of number it got. The price is refused only when the
#: pinned atlas's certified loss does not fit the rotation pool (`shave_kick.b3_fits`), which is a statement about the
#: atlas, not about ranking.


def cut_allowance_w(cuts, flag: bool, d: int, w: int):
    """`Hybrid.AFCut.cutAllowanceW a flag d w` (lane B2, `ShaveCut.lean`), exactly: the per-round operator-norm allowance of
    the declared cuts. `cuts` a compiled `forshor.hybrid-approx-ct/v2` object or `hybrid_census.Cutoffs`."""
    from fractions import Fraction
    from . import aqft_overlay, comparator_overlay as co, hybrid_census as hc
    c = cuts if isinstance(cuts, hc.Cutoffs) else hc.Cutoffs.from_json(cuts)

    def cut(slot, n):
        v = c.cut(slot)
        if v is None:
            return Fraction(0)
        return aqft_overlay.trunc_bound(n, v[1]) if v[0] == "classic" else co.ct_bound(n, v[1])

    return (cut("t1", w) + 2 * cut("t2", d + 1) + (2 if flag else 4) * cut("wide", d + 2) + 2 * cut("carry", d + 1)
            + 4 * cut("accum", d + 1) + 2 * cut("low", w) + cut("t5", w))


def hybrid_twiddles(row):
    """Unsigned middle products of scaledCT / approxCTWith, before the scope chooses plain or kick form."""
    t = int(row["t"]) if row["template"] == "approx_qft" else None
    for (lo, hi), calls in shave_law.ct_twiddles(int(row["xw"])).items():
        if t is not None:
            lo, hi = min(lo, t), min(hi, t)
        yield lo, hi, calls


def hybrid_row_census(pp: ShavedProvider, row: Dict[str, Any]) -> Counter:
    """The AF counts of ONE call of a hybrid census row (`hybrid_census.grouped`): a product at grown widths (a, b) is the
    unsigned AF product on (a - 1, b - 1); a transform on w qubits is the AF CT (its `shave_law.ct_twiddles`; H and the radix
    reversal are Clifford)."""
    tmpl, a, b = row["template"], int(row["xw"]), int(row["zw"])
    if tmpl in HYBRID_PRODUCTS:
        return pp.using_census(a - 1, b - 1, tmpl == "cphase_product")
    if tmpl in HYBRID_TRANSFORMS or tmpl == "approx_qft":
        # `shave_approx_ct(w, t)` (lane B2): the CT recursion whose twiddle is the AF product of the halves' top min(half, t) bits
        out = Counter()
        for x, z, m in hybrid_twiddles(row):
            for k, v in pp.using_census(x, z, False).items():
                out[k] += m * v
        return out
    if tmpl == "leading_qft":
        # `.grow`'s leading-bit plan: per split node min(l, t) min(r, t) direct CPhase gates, no workspace
        t = int(row["t"])
        return Counter({"CP": sum(m * min(lo, t) * min(hi, t) for (lo, hi), m in shave_law.ct_twiddles(a).items())})
    if tmpl == "classic_qft":
        # `.grow`'s order-truncated plan (forshor_aqft's classic m): Lean's truncCPCount direct CPhase gates
        from . import aqft_overlay
        return Counter({"CP": aqft_overlay.trunc_cp_count(a, int(row["t"]))})
    refuse("R:shave-hybrid", f"the AF hybrid has no {tmpl!r} site")


def hybrid_core(pp: ShavedProvider, d: int, w: int) -> Dict[str, Any]:
    """One round's core of the AF hybrid (the hybrid as built: odd modulus, v = 0, exact transforms, the borrowed-helper Step
    3): its census rows with their AF counts and T split, the skeleton (`hybrid_census.core_ops`) and the per-round totals."""
    from . import comparator_overlay as co, hybrid_census as hc
    rows, total = [], Counter()
    base = rot = 0
    for r in hc.grouped(hc.expected_sites(d, w, 0, balanced=False, cutoffs=pp.hybrid_cuts or hc.EXACT,
                                          step3=pp.hybrid_step3)):
        c = hybrid_row_census(pp, r)
        t = pp.tcost(c)
        rows.append({**r, "afXw": int(r["xw"]) - 1 if r["template"] in HYBRID_PRODUCTS else int(r["xw"]),
                     "afZw": int(r["zw"]) - 1 if r["template"] in HYBRID_PRODUCTS else 0,
                     "TBase": int(t.base), "rotations": int(t.rot),
                     "counts": {k: int(c.get(k, 0)) for k in shave_law.KEYS}})
        base, rot = base + r["perRound"] * int(t.base), rot + r["perRound"] * int(t.rot)
        for k, v in c.items():
            total[k] += r["perRound"] * v
    ops = hc.core_ops(d, w, pp.hybrid_step3)
    tof_base, _rot, _ = shave_law.base_and_rotations({"TOF": ops["Toffoli"]}, pp.currency)
    g_t = g_rot = 0
    for g in ops["phase_gradient"]:
        cls = co.gradient_classes(g["n"])
        g_t += g["calls"] * cls["t"]
        g_rot += g["calls"] * cls["rotation"]
    return {"rows": rows, "ops": ops, "siteCounts": {k: int(total.get(k, 0)) for k in shave_law.KEYS},
            "sitesTBase": base, "sitesRotations": rot, "toffoliT": tof_base, "gradientT": g_t, "gradientRotations": g_rot,
            "TBase": base + tof_base + g_t, "rotations": rot + g_rot}


def _shave_hybrid(pp: ShavedProvider, delta: float, readout: str = "semiclassical") -> Dict[str, Any]:
    """The AF hybrid's run in `comparator_overlay.project`'s keys (what `mapping` ranks and `fallback_overlay` starts from):
    xW rounds of the core and the one division of the engine's pool (no design, no cut).

      semiclassical  xW - 1 feed-forward rotations; Q = the measured base d + w + 4 plus the peak extra, 0 for every AF site
                     and transform (P-AF9: 4,399 at 2048); MF 4,400 (every window +0 and rotating);
      coherent       the exponent register replaces the recycled control and its inverse QFT is the lowerer's own
                     (`shave_qft_ext`, the twiddles' 2 extension bits from x's reserve), priced as the reference IQFT;
                     Q = register_width + (d + 1) + w + 2 plus the IQFT's +2 = 8,495 at register_width 4,095
                     (`Shor.IR.HRSHybrid.ShaveCert.afHybrid_coherent_peak2048`, proved: P-AF14); MF 8,496 (derived: the
                     IQFT window rotates)."""
    from . import hybrid_census as hc
    from .mapping import DELTA_VALUES, HYBRID_DELTA
    f, fa = pp.f, pp.fa
    sc = f.sc
    if float(delta) != DELTA_VALUES[HYBRID_DELTA]:
        raise ValueError(f"an HRS-PP-hybrid full-board row is priced at delta {HYBRID_DELTA} only")
    core_ = fa.core(fa.HERO_N)
    w = dict(core_.widths)
    d, wW, R = w["yW"], w["workW"], w["xW"]
    core = hybrid_core(pp, d, wW)
    coherent = readout == "coherent"
    if readout not in ("coherent", "semiclassical"):
        raise ValueError(f"unknown readout {readout!r}")
    iq_counts = pp.qft_census(R)[0]
    iq = pp.tcost(iq_counts)
    if coherent:
        base = int(iq.base) + R * core["TBase"]
        rotations = int(iq.rot) + R * core["rotations"]
    else:
        base = R * core["TBase"]
        rotations = R * core["rotations"] + (R - 1)
    ledger = None
    if pp.hybrid_cuts is None:
        rate = sc.ts_per_rotation(delta, rotations)
        eps = sc.rotation_eps(delta, rotations)
    else:
        # lane B2: the cuts' allowance, R rounds of `cutAllowanceW`, out of the pool before the one division
        from fractions import Fraction
        from .qft_overlay import _lower_float, _upper_float
        per = cut_allowance_w(pp.hybrid_cuts, pp.hybrid_step3 == "flag_carry", d, wW)
        total = R * per
        pool = Fraction(sc.ROTATION_FRACTION) * Fraction(HYBRID_DELTA)
        claimed = total
        if getattr(pp, "original_work_cuts", None) is not None:
            from .shave_cut_design import work_charge
            claimed = work_charge(pp, total, R, wW)
        if not claimed < pool:
            raise ValueError(cut_ledger_refusal(per, R))
        eps = _lower_float((pool - claimed) / rotations)
        rate = sc.ts_per_rotation_eps(eps)
        ledger = {"allowance": "Hybrid.AFCut.cutAllowanceW a flag d w",
                  "formula": CUT_LEDGER_FORMULA.format(wide=2 if pp.hybrid_step3 == "flag_carry" else 4),
                  "perRound": str(per), "rounds": R, "total": str(total), "totalBound": _upper_float(total),
                  "pool": str(pool), "synthesisBudget": str(pool - claimed)}
        if getattr(pp, "original_work_cuts", None) is not None:
            ledger["workBand"] = pp.cut_band_record
    other = OTHER_CURRENCY[pp.currency]
    o_base = o_rot = 0
    for r in core["rows"]:
        t = pp.tcost(Counter(r["counts"]), other)
        o_base, o_rot = o_base + r["perRound"] * int(t.base), o_rot + r["perRound"] * int(t.rot)
    o_base, o_rot = R * (o_base + core["toffoliT"] + core["gradientT"]), R * (o_rot + core["gradientRotations"])
    if coherent:
        o_iq = pp.tcost(iq_counts, other)
        o_base, o_rot = o_base + int(o_iq.base), o_rot + int(o_iq.rot)
    else:
        o_rot += R - 1
    o_rate = (sc.ts_per_rotation(delta, o_rot) if ledger is None
              else sc.ts_per_rotation_eps(float(Fraction(ledger["synthesisBudget"]) / o_rot)))
    terms = {k: 0 for k in hc.TERM_ORDER}
    peak_extra = max(terms.values())
    # every AF site and transform is +0; a slot rotates when one of its rows does; the feed-forward phase between rounds
    # rotates on the recycled control (in the base), +0
    rot_slots = {r["slot"] for r in core["rows"] if r["rotations"]}
    windows = [[s, terms[s], s in rot_slots] for s in hc.TERM_ORDER]
    windows += [["phaseGradient", 0, core["gradientRotations"] > 0]]
    if coherent:
        windows.append(["exponentQft", int(pp.qft_peak(R, pp.impl)), int(iq.rot) > 0])
        peak_extra = max(peak_extra, windows[-1][1])
    else:
        windows.append(["feedForward", 0, R > 1])
    if max(t for _n, t, _r in windows) != peak_extra:
        raise AssertionError("the hybrid's windows do not give its Ross-Selinger peak")
    hbase = hc.coherent_base(R, d, wW) if coherent else hc.measured_base(d, wW)
    qubits = hbase + peak_extra
    tof = R * (core["siteCounts"]["TOF"] + 2 * core["siteCounts"]["CCP"] + core["ops"]["Toffoli"])
    if coherent:
        tof += shave_law.base_and_rotations(iq_counts, pp.currency)[2]
    out = {"mode": "hrs-pp-hybrid-coherent" if coherent else "hrs-pp-hybrid-measured", "pricingRule": MODEL_HYBRID["id"],
           "model": MODEL_HYBRID["id"], "readout": readout,
           "route": "shave", "delta": HYBRID_DELTA, "T": base + rotations * rate, "TBase": int(base),
           "rotations": int(rotations), "tPerRotation": rate, "eps": eps, "rounds": R,
           **({"iqftTBase": int(iq.base), "iqftRotations": int(iq.rot)} if coherent else {"feedForwardRotations": R - 1}),
           "core": {k: core[k] for k in ("TBase", "rotations", "toffoliT", "gradientT", "gradientRotations",
                                         "sitesTBase", "sitesRotations", "siteCounts")},
           "census": [{k: r[k] for k in ("slot", "family", "step", "template", "xw", "zw", "afXw", "afZw", "perRound",
                                         "TBase", "rotations", "t") if k in r} for r in core["rows"]],
           **({"hybridStep3": pp.hybrid_step3} if pp.hybrid_step3 != HYBRID_STEP3_DEFAULT else {}),
           **({"approxCT": pp.hybrid_cuts.to_json(), "cutLedger": ledger} if ledger is not None else {}),
           "ops": core["ops"], "inPlaceToffoli": int(tof),
           "timeline": {"base": hbase, "terms": terms, "peakExtra": peak_extra},
           "qubits": qubits, "qubitsStrict": qubits + STRICT_EXTRA_QUBITS,
           "qubitsMixedFallback": hbase + mf_peak_extra(windows),
           "qubitsStrictMixedFallback": hbase + mf_peak_extra(windows) + STRICT_EXTRA_QUBITS, "windows": windows,
           "exponent": {"exponentBits": R, "registerWidth": R if coherent else 1},
           "qubitsRule": (("the coherent hybrid's live set: exponent register_width + data d + carry 1 + work w + flag 1 + "
                           "Step-4 helper 1, the inverse exponent QFT's +2 (its twiddles' extension bits) the peak, every AF "
                           f"core +0: {qubits:,} at register_width {R:,} (Shor.IR.HRSHybrid.ShaveCert.afHybrid_coherent_peak2048, "
                           "proved: P-AF14, DL10). A mixed-fallback rotation holds one measured ancilla in flight, and the "
                           f"IQFT window rotates: {qubits + 1:,} (derived)")
                          if coherent else
                          "the hybrid's measured base: recycled control 1 + flag 1 + data d + carry 1 + work w + Step-4 "
                          "helper 1 = d + w + 4; every AF product and transform adds 0 (afPeak2048_shaved = 4,399, "
                          "Ross-Selinger; register_width 1 (one recycled control; exponent_bits 4,095)). A mixed-fallback "
                          "rotation holds one measured ancilla in flight: 4,400 (derived)"),
           "widths": {"yW": d, "workW": wW, "xW": R},
           "otherCurrency": {"currency": other, "T": o_base + o_rot * o_rate, "rotations": int(o_rot),
                             "tPerRotation": o_rate},
           "censusTrust": ("the ancilla-free gate law (shave_law) at every core site of hybrid_census.expected_sites; the "
                           "printed shave_hybrid_core is counted against it at verification (shave_ir)")}
    import json
    return json.loads(json.dumps(out))

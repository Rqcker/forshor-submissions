"""The ancilla-free IR agreement (C §3.3): the price of a `.shave` row against the IR ForShor printed for it.

A `submittedOverflow := .shave` policy prints `forshor.shave/v1` (ForShor `Emit/Reflect/AFTargets.lean`,
`shaveDocumentJson`): the certificate, the per-root structural count `shave_census` (with `census_agrees`, Lean's own
comparison against `AF.Rec.census`) and `shave_ir`, a `forshor.ir/v1` document whose templates `shave_(c)product_w<wx>_<wz>` are
the verified `AF.signedPlan` / `cSignedPlan` nodes at every width the board's top call visits, over `CNOT`, `Toffoli`,
`CPhase`, `CCPhase` and calls (`naive_leaf` / `naive_cleaf`, the hand-stated leaves). `agreement` checks, in order:

  1. the document's schema, mode and lowerer, and that `shave_ir` parses with the engine's own `ir_v1` (no new op, no opaque);
  2. the structural count of every root, from the IR alone (`structural`), equals the printed `shave_census` row and that row
     says `census_agrees`;
  3. it equals the AF gate law the provider prices (`shave_law.resources` of `ShavedProvider.census`), channel by channel
     (`h, x, cnot, toffoli, rz`);
  4. on the smallest templates (and on a root, when it is small), `ir_v1.instantiate` + `lowgate_resources` (the engine's
     interpreter, angles from `ShaveOracle`, an `ir_v1.Oracle` subclass) equals the structural count.

Any disagreement raises `ShaveIRMismatch` (`R:shave-ir`): the row is refused, never priced from either side alone. The
returned record is the receipt's `forshorShave` and the panel's `shave.irAgreement`. Nothing here is a theorem.
"""
from __future__ import annotations

from collections import Counter
from fractions import Fraction
from typing import Any, Dict, List, Optional, Tuple

from . import shave_law

DOCUMENT_SCHEMA = "forshor.shave/v1"
LOWERER = "Shor.PhaseProductLowerer.ofPolicyShaved"
CHANNELS = ("h", "x", "cnot", "toffoli", "rz")
#: The IR ops of the ancilla-free lowering and the law's primitive each one is.
OP_KEY = {"CNOT": "CNOT", "Toffoli": "TOF", "CPhase": "CP", "CCPhase": "CCP"}
AF_OPS = set(OP_KEY)
LEAVES = {"naive_leaf": False, "naive_cleaf": True}
DISPATCHERS = {"shave_product": False, "shave_cproduct": True}
MISSING = "shave_width_not_extracted"
#: The largest instantiation `agreement` runs through the engine's interpreter (gates of one template).
SAMPLE_GATE_LIMIT = 60_000
SAMPLES = 3


class ShaveIRMismatch(ValueError):
    """The printed ancilla-free IR and the price disagree (`R:shave-ir`)."""


def _refuse(why: str) -> None:
    raise ShaveIRMismatch(f"R:shave-ir: {why}")


def _ir():
    from . import engine
    engine.load()
    from l2q_full import ir_v1
    return ir_v1


class ShaveOracle:
    """`coeff(l, W)` of a `shave_ir` template: `l` indexes the bands' concatenated points (the policy document's offsets), `W`
    the node's limb width (`AFIR.coeffDispatch`). A subclass of the engine's `ir_v1.Oracle`, built lazily so this module
    imports without the engine."""

    def __new__(cls, lp):
        ir_v1 = _ir()
        from l2q_full import policy as pol

        class _Oracle(ir_v1.Oracle):
            def __init__(self):
                self.po = pol.PolicyOracle(lp, default=None)
                self.bands = [(b.table.name, pol.q(b.table.k)) for b in lp.bands]

            def coeff(self, l, m, table):
                off = 0
                for name, n in self.bands:
                    if l < off + n:
                        return self.po.coeff(l - off, m, name)
                    off += n
                return None

        return _Oracle()


def _resources(c: Counter) -> Dict[str, int]:
    return {k: int(v) for k, v in shave_law.resources(c).items()}


def _counter_of_leaf(ctrl: bool, a: int, b: int) -> Counter:
    return Counter({"CCP" if ctrl else "CP": a * b})


def structural(doc) -> Dict[str, Counter]:
    """`AFIR.templateCounts`: the primitive count of every extracted template (`shave_(c)product_w*`), children first, from the
    parsed IR alone (no instantiation). Refuses an op outside the AF set, a loop or a condition inside a template, a call to
    an unknown template or a leaf call without literal widths, and a call cycle."""
    counts: Dict[str, Counter] = {}
    active: set = set()

    def node(n) -> Counter:
        tag = n[0]
        if tag == "op":
            name = n[1]
            if name not in AF_OPS:
                _refuse(f"op {name!r} is not one of the ancilla-free IR's {sorted(AF_OPS)}")
            return Counter({OP_KEY[name]: 1})
        if tag == "seq":
            out = Counter()
            for b in n[1]:
                out.update(node(b))
            return out
        if tag == "call":
            name = n[1]
            if name in LEAVES:
                ws = n[2]
                if len(ws) != 2 or any(w[0] != "lit" for w in ws):
                    _refuse(f"a call of {name} without two literal widths")
                return _counter_of_leaf(LEAVES[name], ws[0][1], ws[1][1])
            if name.startswith(("shave_product_w", "shave_cproduct_w")):
                return template(name)
            _refuse(f"a template body calls {name!r}")
        _refuse(f"a template body holds a {tag!r} node")

    def template(name) -> Counter:
        if name in counts:
            return counts[name]
        if name in active:
            _refuse(f"template {name} calls itself")
        t = doc.templates.get(name)
        if t is None:
            _refuse(f"template {name} is called and not in the document")
        if t.wParams:
            _refuse(f"template {name} takes width parameters")
        active.add(name)
        counts[name] = node(t.body)
        active.discard(name)
        return counts[name]

    for name in doc.templates:
        if name.startswith(("shave_product_w", "shave_cproduct_w")):
            template(name)
    return counts


def _dispatch(doc, controlled: bool, wx: int, wz: int) -> str:
    """The template the dispatcher routes the call `(controlled, wx, wz)` to (the engine's own guard evaluation)."""
    ir_v1 = _ir()
    name = "shave_cproduct" if controlled else "shave_product"
    t = doc.templates.get(name)
    if t is None:
        _refuse(f"the document has no {name} dispatcher")
    inst = ir_v1.Instantiator(doc, ir_v1.Oracle())
    env = ir_v1._Env({"xw": wx, "zw": wz}, {}, {}, None)
    n = t.body
    while n[0] == "cond":
        n = n[2] if inst.p(env, n[1]) else n[3]
    if n[0] != "call" or n[1] == MISSING:
        _refuse(f"{name} does not route ({wx}, {wz}): the width was not extracted")
    return n[1]


def _instantiate(doc, oracle, name: str, controlled: bool, wx: int, wz: int, *, dispatcher: bool) -> Dict[str, int]:
    ir_v1 = _ir()
    regs = {"x": ir_v1.ExtReg(tuple(range(wx))), "z": ir_v1.ExtReg(tuple(range(wx, wx + wz)))}
    if controlled:
        regs["ctrl"] = ir_v1.ExtReg((wx + wz,))
    w = {"xw": wx, "zw": wz} if dispatcher else {}
    leaves = ir_v1.instantiate(doc, name, oracle, w=w, a={"phi": Fraction(1, 3)}, r=regs, fuel=10 ** 6)
    return ir_v1.lowgate_resources(leaves)


def _sig(name: str) -> Tuple[bool, int, int]:
    ctrl = name.startswith("shave_cproduct_w")
    wx, wz = name.split("_w", 1)[1].split("_")
    return ctrl, int(wx), int(wz)


def agreement(document: Dict[str, Any], provider, *, roots: Optional[List[Tuple[bool, int, int]]] = None,
              samples: int = SAMPLES) -> Dict[str, Any]:
    """Check a printed `forshor.shave/v1` document against `provider` (a `ShavedProvider`). `roots`, when given, are the calls
    the document must cover (the board's: `(False, n, n)` and `(True, n, n)` at `boardWidth`). Returns the agreement record;
    raises `ShaveIRMismatch` (`R:shave-ir`)."""
    ir_v1 = _ir()
    if not isinstance(document, dict) or document.get("schema") != DOCUMENT_SCHEMA:
        _refuse(f"the compiled document is not a {DOCUMENT_SCHEMA} document")
    if document.get("submitted_overflow") != "shave" or document.get("lowerer") != LOWERER:
        _refuse(f"the document does not name the ancilla-free lowerer {LOWERER}")
    if not isinstance(document.get("shave_ir"), dict) or not isinstance(document.get("shave_census"), list):
        _refuse("the document carries no shave_ir or no shave_census")
    try:
        doc = ir_v1.parse_doc(document["shave_ir"])
    except (ir_v1.IRv1Error, KeyError, TypeError, ValueError) as error:
        _refuse(f"shave_ir does not parse: {error}")
    if doc.opaque:
        _refuse(f"shave_ir names opaque functions {sorted(doc.opaque)}; it takes none")
    counts = structural(doc)
    rows = []
    seen = set()
    for entry in document["shave_census"]:
        try:
            sig = (bool(entry["controlled"]), int(entry["wx"]), int(entry["wz"]))
            printed = {k: int(entry[k]) for k in CHANNELS}
        except (KeyError, TypeError, ValueError):
            _refuse(f"a malformed shave_census row {entry!r}")
        if entry.get("census_agrees") is not True:
            _refuse(f"ForShor's own census check failed for {sig}")
        target = _dispatch(doc, *sig)
        if target not in counts:
            _refuse(f"{target} is not an extracted template")
        ir = _resources(counts[target])
        law = _resources(provider.census(sig[1], sig[2], sig[0]))
        if ir != printed:
            _refuse(f"the IR counts {ir} for {sig}, and the document prints {printed}")
        if ir != law:
            _refuse(f"the IR counts {ir} for {sig}, and the ancilla-free gate law prices {law}")
        rows.append({"controlled": sig[0], "wx": sig[1], "wz": sig[2], **ir})
        seen.add(sig)
    for sig in roots or ():
        if tuple(sig) not in seen:
            _refuse(f"the document has no census row for the board's call {tuple(sig)}")
    oracle = ShaveOracle(provider.lp)
    sampled = []
    small = sorted(counts, key=lambda n: (sum(counts[n].values()), n))
    for name in small:
        if len(sampled) >= samples or sum(counts[name].values()) > SAMPLE_GATE_LIMIT:
            break
        ctrl, wx, wz = _sig(name)
        try:
            got = _instantiate(doc, oracle, name, ctrl, wx, wz, dispatcher=False)
        except ir_v1.IRv1Error as error:
            _refuse(f"{name} does not instantiate: {error}")
        if got != _resources(counts[name]):
            _refuse(f"{name} instantiates to {got}, and its structural count is {_resources(counts[name])}")
        sampled.append(name)
    for r in rows:
        if sum(r[k] for k in CHANNELS) <= SAMPLE_GATE_LIMIT:
            got = _instantiate(doc, oracle, "shave_cproduct" if r["controlled"] else "shave_product", r["controlled"],
                               r["wx"], r["wz"], dispatcher=True)
            if got != {k: r[k] for k in CHANNELS}:
                _refuse(f"the dispatcher instantiates ({r['wx']}, {r['wz']}) to {got}, and counts {r}")
            sampled.append(f"{'shave_cproduct' if r['controlled'] else 'shave_product'}({r['wx']}, {r['wz']})")
    return {"verified": True, "irCensusAgrees": True, "route": "shave", "claim": "counted-in-python-checked-against-lean-ir",
            "certificate": document.get("certificate"), "templates": len(counts), "roots": rows, "sampled": sampled}


# ---------------------------------------------------------------------------------------------- the PhaseTripleProduct board

PTP_LOWERER = "Shor.PTP.AF.lower"
PTP_CHANNELS_KEYS = ("wx", "wy", "wz")


def _ops_of(node, out: set) -> None:
    tag = node[0]
    if tag == "op":
        out.add(node[1])
    elif tag == "seq":
        for b in node[1]:
            _ops_of(b, out)
    elif tag in ("adj",):
        _ops_of(node[1], out)
    elif tag == "cond":
        _ops_of(node[2], out)
        _ops_of(node[3], out)
    elif tag == "loop":
        _ops_of(node[4], out)


def ptp_agreement(document: Dict[str, Any], provider) -> Dict[str, Any]:
    """Check a printed ancilla-free PhaseTripleProduct document against `provider` (a `ShavedPTPProvider`): its schema and
    lowerer, every `shave_census` row (`wx, wy, wz` and the five channels, `census_agrees`) against the AF PTP law, and, when it
    carries `shave_ir`, that the IR parses with the engine's `ir_v1` and uses no op outside the AF set (`CPhase`, `CCPhase`,
    `CNOT`, `Toffoli`; the leaf's grid loops included). The template-level count follows when ForShor fixes the PTP IR's
    template names (its PTP printing is in progress); until then the record says so (`irStructural`). Raises
    `ShaveIRMismatch`."""
    if not isinstance(document, dict) or document.get("schema") != DOCUMENT_SCHEMA:
        _refuse(f"the compiled document is not a {DOCUMENT_SCHEMA} document")
    if document.get("submitted_overflow") != "shave" or document.get("lowerer") != PTP_LOWERER:
        _refuse(f"the document does not name the ancilla-free PhaseTripleProduct lowerer {PTP_LOWERER}")
    if not isinstance(document.get("shave_census"), list) or not document["shave_census"]:
        _refuse("the document carries no shave_census")
    rows = []
    for entry in document["shave_census"]:
        try:
            ws = tuple(int(entry[k]) for k in PTP_CHANNELS_KEYS)
            printed = {k: int(entry[k]) for k in CHANNELS}
        except (KeyError, TypeError, ValueError):
            _refuse(f"a malformed shave_census row {entry!r}")
        if entry.get("census_agrees") is not True:
            _refuse(f"ForShor's own census check failed for {ws}")
        law = _resources(shave_law.ptp(*ws, True, True, True, provider.tbands, provider.pbands, provider.cfg))
        if printed != law:
            _refuse(f"the document prints {printed} for {ws}, and the ancilla-free PTP law prices {law}")
        rows.append({"wx": ws[0], "wy": ws[1], "wz": ws[2], **printed})
    if not any((r["wx"], r["wy"], r["wz"]) == (provider.n,) * 3 for r in rows):
        _refuse(f"the document has no census row for the board's call {(provider.n,) * 3}")
    structural_note = "no shave_ir printed"
    if document.get("shave_ir") is not None:
        ir_v1 = _ir()
        try:
            doc = ir_v1.parse_doc(document["shave_ir"])
        except (ir_v1.IRv1Error, KeyError, TypeError, ValueError) as error:
            _refuse(f"shave_ir does not parse: {error}")
        ops: set = set()
        for t in doc.templates.values():
            _ops_of(t.body, ops)
        if ops - AF_OPS:
            _refuse(f"shave_ir uses ops {sorted(ops - AF_OPS)} outside the ancilla-free set")
        structural_note = "parsed; ops within the ancilla-free set; template-level count pending ForShor's PTP template names"
    return {"verified": True, "irCensusAgrees": True, "route": "shave", "board": "ptp",
            "claim": "counted-in-python-checked-against-lean-census", "certificate": document.get("certificate"),
            "roots": rows, "irStructural": structural_note}


# ---------------------------------------------------------------------------------------------- forshor.shave/v2 (symbolic)
#
# ForShor's round-8 document (`AFSym.shaveDocumentJson`): ONE parametric body per band and flavour (`shave_band_<i>`,
# `shave_cband_<i>`), dispatchers `shave_product`/`shave_cproduct` over the widths, the shared adders
# (`shave_maj`/`_uma`/`_addnc`/`_rev`), `shave_qft`/`shave_qft_ext`, `shave_using`/`shave_cusing`, the naive leaves and, on
# the scratch comparator, the whole AF order-finding circuit `shave_shor` (`fullDoc`, the J5 square+strip circuit
# `ReferenceAF.circuitOf`), plus `qubit_label`. Its census rows carry no `census_agrees` (they ARE `AF.Rec.census`). It is
# counted by EVALUATING the control flow at the widths of a call (`Counter`: `cond` guards are width-only, `pow` is the
# engine's builtin opaque), memoised on (template, width arguments, register sizes), never by template name.

DOCUMENT_SCHEMA_V2 = "forshor.shave/v2"
DOCUMENTS = (DOCUMENT_SCHEMA, DOCUMENT_SCHEMA_V2)
#: The circuit each Lean qubit label states (`AFSym.qubitLabel`): (comparator, readout, Q). The route prices the same circuit
#: (J5: `ShavedProvider.coherent` and the readout; the AF hybrid: `ShavedProvider.hybrid`) and admits a full-board row only when
#: the price's Q IS the label's (`full_circuit_check`).
#: COMPAT #18 (lane B, build 16): J5 with the approximate-QFT driver, one theorem for both readouts (J5's figures); with
#: arithmeticCT on the scratch the label names the pending statement (P-AF21q) and says "derived"
LABEL_BY_READOUT = {"Hybrid.J5Aqft.j5AqftR_peak": {"coherent": 12893, "semiclassical": 8799},
                    "Hybrid.J5Aqft.J5AqftPeakRAStmt (pending, P-AF21q)": {"coherent": 12893, "semiclassical": 8799},
                    # DL18 (8af0e74e6): every role choice, arithmeticCT on the scratch by hand (P-AF21p + B16b)
                    "Hybrid.J5Aqft.j5AqftR_peakA": {"coherent": 12893, "semiclassical": 8799},
                    # B20 (lane B, m1): the named run bound (Q <= 8,799 / 12,893), the plain policy run's label
                    "Hybrid.J5Aqft.j5AqftR_runPeak2048": {"coherent": 12893, "semiclassical": 8799},
                    # B20fit / DL21: the bound at the one-qubit negation (coherent at a 4,095-qubit exponent register)
                    "Hybrid.J5Aqft.j5AqftR_runPeak2048_oneQubit": {"coherent": 12893, "semiclassical": 8799}}
#: DL18 (8af0e74e6, `HANDOVER_SUBS_CERT18`): a label under a kick form or banded QFTs names no theorem; the figure is the
#: unkicked (exact-QFT) circuit's, `theorem_plain`
LABEL_NONE = "none (derived)"
#: DL18: the kick-form full board's certificate where a statement covers it (K5: P-AF16 / P-AF16h), per (comparator,
#: readout), policy board, plain J5 / plain hybrid; every other kick-form board (the cut / flag-carry / driver hybrid, the
#: tree's J5), a banded run and a quotient board in kick form print `derived`
KICK_CERTIFICATES = {("scratch", "coherent"): "Shor.AF.j5_coherent_kick",
                     ("scratch", "semiclassical"): "Shor.AF.j5_semiclassical_kick",
                     ("hybrid", "coherent"): "Shor.AF.hybrid_coherent_kick",
                     ("hybrid", "semiclassical"): "Shor.AF.hybrid_measured_kick"}
#: ... and the statement each one proves (the status `certified: <theorem> : <statement> ...`)
KICK_STATEMENTS = {"Shor.AF.j5_coherent_kick": "KickCert.J5CoherentKickCorrectStmt P",
                   "Shor.AF.j5_semiclassical_kick": "KickCert.J5SemiclassicalKickCorrectStmt P",
                   "Shor.AF.hybrid_coherent_kick": "KickCert.HybridCoherentKickCorrectStmt P",
                   "Shor.AF.hybrid_measured_kick": "KickCert.HybridMeasuredKickCorrectStmt P",
                   # #27k, DL19 (7b07dd5fb, lane K2): the tree twins, every policy and tree, no hypotheses
                   "Shor.AF.j5_tree_coherent_kick": "KickCert.J5TreeCoherentKickCorrectStmt P t",
                   "Shor.AF.j5_tree_semiclassical_kick": "KickCert.J5TreeSemiclassicalKickCorrectStmt P t",
                   "Shor.AF.tree_hybrid_coherent_kick": "KickCert.TreeHybridCoherentKickCorrectStmt P t",
                   "Shor.AF.tree_hybrid_measured_kick": "KickCert.TreeHybridMeasuredKickCorrectStmt P t",
                   # Flag-carry and cut variants on the tree lowerer.
                   "Shor.AF.tree_cut_measured_kick": "CutHybridMeasuredKickCorrectStmtL P t (ofTreeShaved P t) a flag",
                   "Shor.AF.tree_cut_coherent_kick": "CutHybridCoherentKickCorrectStmtL P t (ofTreeShaved P t) a flag",
                   "Shor.AF.tree_flag_measured_kick": "FlagHybridMeasuredKickCorrectStmtL P t (ofTreeShaved P t)",
                   "Shor.AF.tree_flag_coherent_kick": "FlagHybridCoherentKickCorrectStmtL P t (ofTreeShaved P t)"}
#: Use the effective cuts, including merged driver choices. Any nonempty cut set selects `cut`;
#: `flag` is the flag-carry Step 3 with no cuts. Correctness and peak have separate proof obligations.
TREE_VARIANT_KICK_STAGED = {
    ("flag", "semiclassical"): "Shor.AF.tree_flag_measured_kick",
    ("flag", "coherent"): "Shor.AF.tree_flag_coherent_kick",
    ("cut", "semiclassical"): "Shor.AF.tree_cut_measured_kick",
    ("cut", "coherent"): "Shor.AF.tree_cut_coherent_kick"}
#: the whole-run peak equalities (Tree17hPeak.md): LeafForm (a uniform or cma leaf's scopes only), 4 <= W <= 64, the full
#: board; measured Q = 4399 + cat + car + 1, coherent Q = xW + 4398 + cat + car + 2 (odd N, the original QFTReserveOK)
TREE_VARIANT_KICK_PEAK_STAGED = {k: v + "_peak" for k, v in TREE_VARIANT_KICK_STAGED.items()}
#: the circuit constructors the promoted print must name as the kick block's lowerer (DriverMerge: the DL19 kick block names
#: the uncut run; `cutRunL` fixes the cut circuit), per (variant, readout): a cut record `a` (a non-none merge) the cut
#: constructors, the flag-only branch its own (lane K, G/FROM_K_17h.md); never the uncut lowerer
TREE_VARIANT_KICK_LOWERER = {
    ("cut", "semiclassical"): "Shor.IR.HRSHybrid.ShaveKick.afCutMeasuredHybridLK",
    ("cut", "coherent"): "Shor.IR.HRSHybrid.ShaveKick.afCutCoherentHybridLK",
    ("flag", "semiclassical"): "Shor.IR.HRSHybrid.ShaveKick.afFlagMeasuredHybridLK",
    ("flag", "coherent"): "Shor.IR.HRSHybrid.ShaveKick.afFlagCoherentHybridLK"}
#: Staged kick-form peak labels (pilot coverage), each cited only on its exact configuration: board, comparator, readout,
#: the scope map (None: one leaf form on every scope, the statements' `LeafForm`), the bridge from the printed choice to
#: the statement where the printer names one, and the kind (`exact` / `upper`: the label must read the same).
#: A price needs the theorem and its printing bridge at the active verifier pin.
def _peak(board, comparator, readout, bridge=None, scopes=None, kind="exact", variant="plain", lowerer=None):
    return {"board": board, "comparator": comparator, "readout": readout, "bridge": bridge, "scopes": scopes, "kind": kind,
            "variant": variant, "lowerer": lowerer}


KICK_PEAK_STAGED = {
    # G20 (HANDOVER_G20 §2): the plain boards, one form on every scope
    "Shor.AF.j5_semiclassical_kick_peak": _peak("policy", "scratch", "semiclassical", "Shor.AF.KickBoardQ.j5Semi_printed"),
    "Shor.AF.j5_coherent_kick_peak": _peak("policy", "scratch", "coherent", "Shor.AF.KickBoardQ.j5Coh_printed"),
    "Shor.AF.j5_tree_semiclassical_kick_peak": _peak("tree", "scratch", "semiclassical", "Shor.AF.KickBoardQ.j5TreeSemi_printed"),
    "Shor.AF.j5_tree_coherent_kick_peak": _peak("tree", "scratch", "coherent", "Shor.AF.KickBoardQ.j5TreeCoh_printed"),
    "Shor.AF.tree_hybrid_measured_kick_peak": _peak("tree", "hybrid", "semiclassical", "Shor.AF.KickBoardQ.treeHybMeas_printed"),
    "Shor.AF.tree_hybrid_coherent_kick_peak": _peak("tree", "hybrid", "coherent", "Shor.AF.KickBoardQ.treeHybCoh_printed"),
    "Shor.AF.hybrid_measured_kick_peak": _peak("policy", "hybrid", "semiclassical", "Shor.AF.KickBoardQ.hybMeas_printed"),
    "Shor.AF.hybrid_coherent_kick_peak": _peak("policy", "hybrid", "coherent", "Shor.AF.KickBoardQ.hybCoh_printed"),
    "Shor.AF.SF17p.j5_semiclassical_partial": _peak("policy", "scratch", "semiclassical", scopes={"qftData": ("b2r", "auto")}),
    # D1tree HANDOVER_TreePartial: the measured tree hybrid's partial cells, exact scope maps (T-17s exact; T-17f upper)
    "Shor.AF.SF17p.hyb_T17s_peak": _peak("tree", "hybrid", "semiclassical", scopes={"step1": ("b2r", 13)}),
    "Shor.AF.SF17p.hyb_T17f_peak": _peak("tree", "hybrid", "semiclassical", scopes={"qftComparator": ("b2r", "auto")},
                                         kind="upper"),
    # D1tree WorkBand.md: the comparator-only cut hybrid (route A, measured), an upper bound only (Q <= 4399 + W + (W - 2);
    # 4,493 at W 48, g 4), at the EFFECTIVE cut record (e.g. t1 / t5 truncated 35 with t2 leadingBit 45 under the work band);
    # outside LeafForm, so neither the #17h all-scope equality nor T-17f's uncut bound is inherited
    "Shor.AF.SF17h.cut_comparator_peak_le": _peak(
        "policy", "hybrid", "semiclassical", "Shor.AF.KickBoardQ.cutCmp_printed", scopes={"qftComparator": ("b2r", "auto")}, kind="upper", variant="cut",
        lowerer="Shor.IR.HRSHybrid.ShaveKick.afCutMeasuredHybridLK"),
    "Shor.AF.SF17h.tree_cut_comparator_peak_le": _peak(
        "tree", "hybrid", "semiclassical", "Shor.AF.KickBoardQ.treeCutCmp_printed", scopes={"qftComparator": ("b2r", "auto")}, kind="upper", variant="cut",
        lowerer="Shor.IR.HRSHybrid.ShaveKick.afCutMeasuredHybridLK"),
}
# Both templates use the same constructor name, at different lowerer arguments.
for (_variant, _readout), _tree_name in TREE_VARIANT_KICK_STAGED.items():
    _suffix = "Meas" if _readout == "semiclassical" else "Coh"
    for _board in ("policy", "tree"):
        _is_tree = _board == "tree"
        _name = _tree_name if _is_tree else _tree_name.replace(".tree_", ".")
        _stem = "tree" + _variant.capitalize() if _is_tree else _variant
        _constructor = TREE_VARIANT_KICK_LOWERER[_variant, _readout]
        KICK_PEAK_STAGED[_name + "_peak"] = _peak(
            _board, "hybrid", _readout, f"Shor.AF.KickBoardQ.{_stem}{_suffix}_printed",
            variant=_variant, lowerer=_constructor)

#: (compat) the plain-board entries, per (board, comparator, readout)
KICK_PEAK_PILOT = {(v["board"], v["comparator"], v["readout"]): (t, v["bridge"]) for t, v in KICK_PEAK_STAGED.items()
                   if v["scopes"] is None and v["variant"] == "plain"}
KICK_PEAK_PILOT_NAMES = set(KICK_PEAK_STAGED)

# These two tree lemmas quantify over the tree, but specialize the kick parameters.
TREE_PARTIAL_LAYOUTS = {"Shor.AF.SF17p.hyb_T17s_peak": (44, 3, 4486),
                        "Shor.AF.SF17p.hyb_T17f_peak": (48, 4, 4493)}


def _scope_sig(scopes) -> Optional[Dict[str, tuple]]:
    if not isinstance(scopes, dict):
        return None
    return {s: (v.get("form"), v.get("mstar")) for s, v in scopes.items()}


def kick_peak_pilot(label, *, tree: bool, comparator: str, readout: str, scopes=None, leaf_only: Optional[bool] = None,
                    q: Optional[int] = None, board_scopes=None, variant: Optional[str] = None,
                    lowerer: Optional[str] = None, params=None) -> Optional[Dict[str, Any]]:
    """The staged peak a kick-form label cites ({theorem, bridge, kind, matches, bridged, promoted, exact}), or None when it
    cites none. `matches`: the board, comparator, readout and (with `scopes`) the scope map are the entry's; `kind`: the
    label's reading (an upper bound or an equality) is the entry's; with `q`, the label states this Q."""
    if not isinstance(label, dict) or label.get("theorem") not in KICK_PEAK_STAGED:
        return None
    thm = label["theorem"]
    e = KICK_PEAK_STAGED[thm]
    status = str(label.get("lean_qubits_status", ""))
    upper = status.startswith("Lean-certified upper bound")
    cfg = (e["board"], e["comparator"], e["readout"]) == ("tree" if tree else "policy", comparator, readout) and \
        (variant or "plain") == e["variant"]
    if e["lowerer"] is not None:
        cfg = cfg and isinstance(lowerer, str) and (lowerer == e["lowerer"] or lowerer.startswith(e["lowerer"] + " "))
        if e["variant"] in ("flag", "cut"):
            cfg = cfg and _cut_lowerer_printed(e["variant"], readout, lowerer, tree=tree)
    if scopes is not None:
        if thm in TREE_PARTIAL_LAYOUTS:
            cfg = (cfg and lowerer == "Shor.IR.HRSHybrid.ShaveKick.afTreeMeasuredHybridK / afTreeCoherentHybridK"
                   and isinstance(params, dict) and (params.get("W"), params.get("g"), q) == TREE_PARTIAL_LAYOUTS[thm])
        sig = _scope_sig(scopes)
        if e["scopes"] is not None:
            cfg = cfg and sig == e["scopes"]
        else:
            # the plain statements: one form on every scope of the board (G20's `stmtForm`)
            cfg = cfg and board_scopes is not None and set(board_scopes) <= set(sig) and len(set(sig.values())) == 1
    bridged = e["bridge"] is None or e["bridge"] in status
    kind_ok = upper == (e["kind"] == "upper")
    q_ok = q is None or label.get("lean_qubits", label.get("qubits")) == q
    from .shave_provider import pinned_theorems
    shipped = pinned_theorems()
    promoted = thm in shipped and (e["bridge"] is None or e["bridge"] in shipped)
    return {"theorem": thm, "bridge": e["bridge"], "kind": e["kind"], "key": [e["board"], e["comparator"], e["readout"]],
            "matches": cfg, "bridged": bridged, "kindMatches": kind_ok, "qMatches": q_ok,
            "promoted": promoted, "exact": promoted and cfg and bridged and kind_ok and q_ok and e["kind"] == "exact"}


def _cut_lowerer_printed(variant: str, readout: str, lowerer: Optional[str], *, tree: bool = True) -> bool:
    tok = TREE_VARIANT_KICK_LOWERER[(variant, readout)]
    arguments = "P t (ofTreeShaved P t)" if tree else "P .bands (ofPolicyShaved P)"
    suffix = " a flag" if variant == "cut" else ""
    return lowerer == f"{tok} ({arguments} sigma p{suffix})"


def variant_kick_certificate(variant: Optional[str], readout: str, *, tree: bool, lowerer: Optional[str]) -> str:
    """Cite a pinned cut/flag theorem only for the printed policy or tree constructor."""
    from .shave_provider import pinned_theorems
    if variant not in ("flag", "cut") or not _cut_lowerer_printed(variant, readout, lowerer, tree=tree):
        return DERIVED
    name = TREE_VARIANT_KICK_STAGED[(variant, readout)]
    if not tree:
        name = name.replace(".tree_", ".")
    return name if name in pinned_theorems() else DERIVED


def tree_variant_kick_peak(variant: Optional[str], readout: str, label: Optional[Dict[str, Any]], q: int, *,
                           leaf_only: bool, W: int, lowerer: Optional[str]) -> Optional[str]:
    """The #17h tree peak theorem that makes this kick-form Q exact, or None: promoted, a variant it states, a leaf kick
    form only (LeafForm), 4 <= W <= 64, the printed cut lowerer, and the label naming the theorem at this Q."""
    if variant not in ("flag", "cut") or not leaf_only or not 4 <= int(W) <= 64:
        return None
    name = TREE_VARIANT_KICK_PEAK_STAGED[(variant, readout)]
    if not _cut_lowerer_printed(variant, readout, lowerer) or not isinstance(label, dict) or label.get("theorem") != name \
            or label.get("lean_qubits", label.get("qubits")) != q:
        return None
    from .shave_provider import pinned_theorems
    bridge = KICK_PEAK_STAGED[name]["bridge"]
    if not {name, bridge} <= pinned_theorems() or bridge not in str(label.get("lean_qubits_status", "")):
        return None
    return name


DERIVED = "derived"
#: #27k: the tree's kick-form certificates, per (comparator, readout), as DL19 prints them (lanes/lean/HANDOVER_SUBS_27k19.md):
#: the plain core only (borrowed-helper Step 3, no cuts, no driver; flag / cuts / driver stay derived). Peaks stay derived.
TREE_KICK_CERTIFICATES = {            # (unannotated: release/make_shave_pins_patch.py harvests `NAME = {` tables)
    ("scratch", "coherent"): "Shor.AF.j5_tree_coherent_kick",
    ("scratch", "semiclassical"): "Shor.AF.j5_tree_semiclassical_kick",
    ("hybrid", "coherent"): "Shor.AF.tree_hybrid_coherent_kick",
    ("hybrid", "semiclassical"): "Shor.AF.tree_hybrid_measured_kick"}
LABEL_CIRCUITS = {
    # lane Q (COMPAT #12): the AF quotient-stream board's label, a statement (P-Q4 staged; `lean_qubits_status` says so)
    "Shor.AF.Quotient.QuotientPeak2048Stmt": ("quotient", "semiclassical", 4412),
    "Shor.AF.Quotient.QuotientTreePeak2048Stmt": ("quotient", "semiclassical", 4412),     # the tree board's (ofTreeShaved)
    # lane Q's kick / banded labels: Q = 4,398 + W + max(14, W) at the printed W (None: the label states the priced Q, and
    # `shave_quotient.check_kick_document` holds the printed W / g / m* and Q to the price)
    "Shor.AF.Quotient.QuotientSemiclassicalKickPeak2048Stmt": ("quotient", "semiclassical", None),
    # ... and on the tree board (Q15, `AF.Quotient.Kick.attest` through `TreeCell.attestKick`: `full_board.qubit_label`)
    "Shor.AF.Quotient.QuotientTreeSemiclassicalKickPeak2048Stmt": ("quotient", "semiclassical", None),
    # DL18: P-Q4 and P-Q5 C2 proved: the quotient boards' labels name the theorems (the kick peak only where it covers the
    # choice: the policy board, one-qubit negation, the profile's scopes, 4 <= W <= 64)
    "Shor.AF.Quotient.quotientPeak2048": ("quotient", "semiclassical", 4412),
    "Shor.AF.Quotient.quotientTreePeak2048": ("quotient", "semiclassical", 4412),
    "Shor.AF.Quotient.quotientSemiclassicalKickPeak2048": ("quotient", "semiclassical", None),
    # DL19: the tree twin of the kick peak (P-Q5)
    "Shor.AF.Quotient.quotientTreeSemiclassicalKickPeak2048": ("quotient", "semiclassical", None),
    "Shor.AF.Quotient.quotientSemiclassicalKickStepsPeak2048": ("quotient", "semiclassical", None),
    "Shor.AF.Quotient.quotientTreeSemiclassicalKickStepsPeak2048": ("quotient", "semiclassical", None),
    # DL7 (a1a4746fa)
    "Shor.PhaseProductLowerer.ReferenceAF.coherentTarget2048": ("scratch", "coherent", 12893),
    "Shor.PhaseProductLowerer.ReferenceAF.semiclassical2048": ("scratch", "semiclassical", 8799),
    "Hybrid.AFP9.afBench2048": ("hybrid", "semiclassical", 4399),
    # DL8 (54f9d6ab1, `AFFullDoc.fullBoardLabel`: every admissible policy)
    "Shor.PhaseProductLowerer.ReferenceAF.j5CoherentPeak2048": ("scratch", "coherent", 12893),
    "Shor.PhaseProductLowerer.ReferenceAF.j5SemiclassicalPeak2048": ("scratch", "semiclassical", 8799),
    "Hybrid.AFProvider.afPeak2048_shaved": ("hybrid", "semiclassical", 4399),
    # Lean 6d2aa31fc (round 13): the coherent hybrid's label, a statement (P-AF14, `lean_qubits_status` says so)
    "Shor.IR.HRSHybrid.ShaveCert.AFHybridCoherentPeak2048Stmt": ("hybrid", "coherent", 8495),
    # DL10 (acd819f71): P-AF14 proved; J5 through the tree lowerer (`AFTreeShorDoc.treeFullBoardLabel`)
    "Shor.IR.HRSHybrid.ShaveCert.afHybrid_coherent_peak2048": ("hybrid", "coherent", 8495),
    "Shor.PhaseProductLowerer.ReferenceAF.j5TreeCoherentPeak2048": ("scratch", "coherent", 12893),
    "Shor.PhaseProductLowerer.ReferenceAF.j5TreeSemiclassicalPeak2048": ("scratch", "semiclassical", 8799),
    # Lean c5ed55f86 (DL11): the AF hybrid through the tree lowerer (P-AF13 / P-AF14 ported to `ofTreeShaved`)
    "Shor.IR.HRSHybrid.ShaveCert.afTreeHybrid_coherent_peak2048": ("hybrid", "coherent", 8495),
    "Shor.IR.HRSHybrid.ShaveCert.afTreePeak2048": ("hybrid", "semiclassical", 4399),
    # af/build15 (657981bb5; the template-policy #101 prints, build_scope/build15/template_policy): the printed J5
    # semiclassical and hybrid labels' theorem names
    "Shor.PhaseProductLowerer.ReferenceAF.j5Semiclassical_peak2048": ("scratch", "semiclassical", 8799),
    "Shor.IR.HRSHybrid.ShaveCert.afHybrid_coherent_peak2048_printed": ("hybrid", "coherent", 8495),
    "Shor.IR.HRSHybrid.ShaveCert.afHybrid_measured_peak2048": ("hybrid", "semiclassical", 4399),
    # DL18's printed names on the tree and the flag-carry hybrid (the pilot's prints, wb-frozen-DL18)
    "Shor.PhaseProductLowerer.ReferenceAF.j5TreeSemiclassical_peak2048": ("scratch", "semiclassical", 8799),
    "Shor.IR.HRSHybrid.ShaveCert.afTreeHybrid_coherent_peak2048_printed": ("hybrid", "coherent", 8495),
    "Shor.IR.HRSHybrid.ShaveCert.afTreeHybrid_measured_peak2048": ("hybrid", "semiclassical", 4399),
    "Shor.IR.HRSHybrid.ShaveCert.afFlagHybrid_coherent_peak2048_printed": ("hybrid", "coherent", 8495),
    "Shor.IR.HRSHybrid.ShaveCert.afTreeFlagHybrid_coherent_peak2048_printed": ("hybrid", "coherent", 8495),
    # ... and the flag-carry / cut hybrids' measured labels as DL18 prints them (`theorem_plain` under a kick form; lane
    # Bpy's prints, print18/)
    "Shor.IR.HRSHybrid.ShaveCert.afFlagHybrid_measured_peak2048": ("hybrid", "semiclassical", 4399),
    "Shor.IR.HRSHybrid.ShaveCert.afCutHybrid_measured_peak2048": ("hybrid", "semiclassical", 4399),
    # DL18's printed cut / tree-cut / tree-flag labels (subs's prints, build_scope/m6/print18)
    "Shor.IR.HRSHybrid.ShaveCert.afCutHybrid_coherent_peak2048_printed": ("hybrid", "coherent", 8495),
    "Shor.IR.HRSHybrid.ShaveCert.afTreeCutHybrid_coherent_peak2048_printed": ("hybrid", "coherent", 8495),
    "Shor.IR.HRSHybrid.ShaveCert.afTreeCutHybrid_measured_peak2048": ("hybrid", "semiclassical", 4399),
    "Shor.IR.HRSHybrid.ShaveCert.afTreeFlagHybrid_measured_peak2048": ("hybrid", "semiclassical", 4399),
    # lane B (proved by hand): B1 the flag-carry Step 3 (`ShaveFlagTemplates.flagLabel`), B2 the approximate-CT cuts
    # (`ShaveCutTemplates.cutLabel`, either Step 3); the figures are the hybrid's
    "Shor.IR.HRSHybrid.ShaveCert.afFlagPeak2048_shaved": ("hybrid", "semiclassical", 4399),
    "Shor.IR.HRSHybrid.ShaveCert.afFlagHybrid_coherent_peak2048": ("hybrid", "coherent", 8495),
    "Shor.IR.HRSHybrid.ShaveCert.afTreeFlagPeak2048": ("hybrid", "semiclassical", 4399),
    "Shor.IR.HRSHybrid.ShaveCert.afTreeFlagHybrid_coherent_peak2048": ("hybrid", "coherent", 8495),
    "Shor.IR.HRSHybrid.ShaveCert.afCutPeak2048_shaved": ("hybrid", "semiclassical", 4399),
    "Shor.IR.HRSHybrid.ShaveCert.afCutHybrid_coherent_peak2048": ("hybrid", "coherent", 8495),
    "Shor.IR.HRSHybrid.ShaveCert.afTreeCutPeak2048": ("hybrid", "semiclassical", 4399),
    "Shor.IR.HRSHybrid.ShaveCert.afTreeCutHybrid_coherent_peak2048": ("hybrid", "coherent", 8495),
}
#: The hybrid variant a label theorem states (`plain` for every other label): lane B's flag-carry and cut theorems.
LABEL_VARIANT = {t: ("flag" if ".afFlag" in t or ".afTreeFlag" in t else "cut")
                 for t in LABEL_CIRCUITS if ".afFlag" in t or ".afTreeFlag" in t or ".afCut" in t or ".afTreeCut" in t}
#: Lane B's certificates (`flagCertificateFor` / `cutCertificateFor`), per (variant, readout), policy and tree boards.
VARIANT_CERTIFICATES = {
    ("flag", "semiclassical"): "Shor.IR.HRSHybrid.ShaveCert.afFlagHybrid_measured_correct",
    ("flag", "coherent"): "Shor.IR.HRSHybrid.ShaveCert.afFlagHybrid_coherent_correct",
    ("cut", "semiclassical"): "Shor.IR.HRSHybrid.ShaveCert.afCutHybrid_measured",
    ("cut", "coherent"): "Shor.IR.HRSHybrid.ShaveCert.afCutHybrid_coherent",
}
TREE_VARIANT_CERTIFICATES = {
    ("flag", "semiclassical"): "Shor.IR.HRSHybrid.ShaveCert.afTreeFlagHybrid_measured_correct",
    ("flag", "coherent"): "Shor.IR.HRSHybrid.ShaveCert.afTreeFlagHybrid_coherent_correct",
    ("cut", "semiclassical"): "Shor.IR.HRSHybrid.ShaveCert.afTreeCutHybrid_measured",
    ("cut", "coherent"): "Shor.IR.HRSHybrid.ShaveCert.afTreeCutHybrid_coherent",
}


def hybrid_variant(step3: Optional[str], cuts) -> str:
    """`cut` when the hybrid carries approximate-CT cuts (either Step 3), `flag` for the flag-carry Step 3 alone, else
    `plain` (`ShavedProvider.hybrid_variant`)."""
    if cuts:
        return "cut"
    return "flag" if step3 == "flag_carry" else "plain"
#: The certificate DL8 prints for each full-board circuit (`AFFullDoc.certificateFor`) and the status it states.
CERTIFICATES = {
    # P-AF12 is proved (DL10): the J5 theorems (DL8 printed the statements `J5*CorrectStmt`)
    ("scratch", "coherent"): "Shor.PhaseProductLowerer.ReferenceAF.j5_coherent_correct",
    ("scratch", "semiclassical"): "Shor.PhaseProductLowerer.ReferenceAF.j5_semiclassical_correct",
    # P-AF13 is proved: Lean 6d2aa31fc prints the theorems (DL8 printed the statements `AFHybrid*CorrectStmt`)
    ("hybrid", "semiclassical"): "Shor.IR.HRSHybrid.ShaveCert.afHybrid_measured_correct",
    ("hybrid", "coherent"): "Shor.IR.HRSHybrid.ShaveCert.afHybrid_coherent_correct",
    # lane Q (COMPAT #12): the quotient-stream board's certificate is pending (P-Q2 / P-Q4 staged); ForShor prints "pending"
    ("quotient", "semiclassical"): "Shor.AF.Quotient.quotientSemiclassicalCorrect",       # DL18 (P-Q4); was "pending"
}
#: af/build15 (`AFSym.certificateFor`, `Proofs/ShavePrinted.lean`): the coherent hybrid's certificate at the printed circuit
#: (P-AF14 carried to the printed document), accepted beside the theorem it restates.
PRINTED_CERTIFICATES = {"Shor.IR.HRSHybrid.ShaveCert.afHybrid_coherent_correct":
                        ("Shor.IR.HRSHybrid.ShaveCert.afHybrid_coherent_correct_printed",),
                        # DL18: the same at the printed circuit on the tree and the flag-carry hybrid
                        "Shor.IR.HRSHybrid.ShaveCert.afTreeHybrid_coherent_correct":
                        ("Shor.IR.HRSHybrid.ShaveCert.afTreeHybrid_coherent_correct_printed",),
                        "Shor.IR.HRSHybrid.ShaveCert.afFlagHybrid_coherent_correct":
                        ("Shor.IR.HRSHybrid.ShaveCert.afFlagHybrid_coherent_correct_printed",),
                        "Shor.IR.HRSHybrid.ShaveCert.afTreeFlagHybrid_coherent_correct":
                        ("Shor.IR.HRSHybrid.ShaveCert.afTreeFlagHybrid_coherent_correct_printed",),
                        "Shor.IR.HRSHybrid.ShaveCert.afCutHybrid_coherent":
                        ("Shor.IR.HRSHybrid.ShaveCert.afCutHybrid_coherent_printed",),
                        "Shor.IR.HRSHybrid.ShaveCert.afTreeCutHybrid_coherent":
                        ("Shor.IR.HRSHybrid.ShaveCert.afTreeCutHybrid_coherent_printed",),
                        # a print before DL18 names the quotient boards' certificate as pending (an under-claim)
                        "Shor.AF.Quotient.quotientSemiclassicalCorrect": ("pending",),
                        "Shor.AF.Quotient.quotientTreeSemiclassicalCorrect": ("pending",)}
#: The tree's full board (`AFTreeShorDoc.treeCertificateFor`: P-AF12 ported to `ofTreeShaved`).
TREE_CERTIFICATES = {
    ("scratch", "coherent"): "Shor.PhaseProductLowerer.ReferenceAF.j5Tree_coherent_correct",
    ("scratch", "semiclassical"): "Shor.PhaseProductLowerer.ReferenceAF.j5Tree_semiclassical_correct",
    ("hybrid", "semiclassical"): "Shor.IR.HRSHybrid.ShaveCert.afTreeHybrid_measured_correct",
    ("hybrid", "coherent"): "Shor.IR.HRSHybrid.ShaveCert.afTreeHybrid_coherent_correct",
    ("quotient", "semiclassical"): "Shor.AF.Quotient.quotientTreeSemiclassicalCorrect",   # DL18 (P-Q4); was "pending"
}
CIRCUIT_NAMES = {"scratch": "J5 square+strip AF reference circuit (scratch comparator)",
                 "quotient": "ancilla-free quotient-stream multiplier (W1)",
                 "hybrid": "ancilla-free HRS-PP-hybrid"}


#: T-20jk (lane B's B20fit on G20, `lanes/Bpy/b20fit/`; lane D4tree `T20JK_PEAK.md`): the label theorem of the tree's J5 +
#: driver in kick form where `TreePilot.t20jk_peak`'s conditions hold. It is stated for the shipped tree only; its coverage
#: is the price's to check (`shave_kick_scoped.t20jk_peak_coverage`). Only the resolved name has a print bridge.
TREE_DRIVER_KICK_PEAKS = frozenset({"Hybrid.J5Aqft.KickCert.TreePilot.t20jk_peak",
                                    # D4tree `HANDOVER_RESOLVED_GUARD.md`: the resolved TreeCell's citation (any tree)
                                    "Hybrid.J5Aqft.KickCert.TreeMenu.t20jk_covered_peak"})
#: the plain theorems a tree's label may name: the tree lowerer's own (`ofTreeShaved`). A policy board's J5 / hybrid name
#: states another circuit (`ofPolicyShaved`), so on the tree's mixed run it is a substitution and is refused
TREE_PLAIN_THEOREMS = frozenset(k for k in LABEL_CIRCUITS if ".j5Tree" in k or ".afTree" in k)


def kick_headline_check(label: Optional[Dict[str, Any]], kick_q: int, kick_strict: int) -> Optional[str]:
    """Lane G (G19): a kick-form label prints the kick-form board's Q as its headline (`qubits`, `lean_qubits`,
    `qubits_strict`), the plain figure beside it (`qubits_plain`); the headline must be this route's price. None when the
    label prints no kick headline (DL18) or it agrees."""
    if not isinstance(label, dict) or label.get("qubits_plain") is None:
        return None
    got = (label.get("qubits"), label.get("lean_qubits"), label.get("qubits_strict"))
    want = (kick_q, kick_q, kick_strict)
    if got != want:
        return (f"R:shave-full-circuit: the document's kick-form label headlines {got} (qubits, lean_qubits, strict), and "
                f"this route prices {want}")
    return None


def full_circuit_check(label: Optional[Dict[str, Any]], readout: str, comparator: str, priced: int, *,
                       priced_mf: Optional[int] = None, certificate: Optional[str] = None,
                       exponent_width: Optional[int] = None, tree: bool = False, synthesis: Optional[str] = None,
                       measured: Optional[bool] = None, variant: Optional[str] = None,
                       signed_charge: Optional[int] = None, kick: bool = False, band: bool = False,
                       tree_driver: bool = False, quotient_certificate: Optional[str] = None,
                       kick_lowerer: Optional[str] = None, driver: bool = False, scaled_route: str = "A",
                       driver_certificate: Optional[str] = None) -> Optional[str]:
    """The refusal of a full-board row whose printed document's qubit label is not the circuit and Q priced here, or None.
    No label (no document: an offline price) is not checked. ForShor prints one label per design (`AFSym.qubitLabel`); its
    theorem names the circuit (comparator and readout) and its `qubits` the Ross-Selinger peak, which must equal the priced
    Q exactly (a mixed-fallback Q is priced on top of it, `shave_view.RS_MF_NOTE`)."""
    if label is None:
        return None
    # PREAUDIT B2: a label whose theorem is none or derived cannot headline its figure as certified (DL18 prints `qubits_status`
    # "Lean-certified" beside `theorem: none (derived)` on every kick-form and banded board: printed != priced)
    if isinstance(label, dict):
        qs = str(label.get("qubits_status", ""))
        thm = label.get("theorem")
        if qs.lower().startswith(("lean-certified", "certified")) and (
                thm is None or thm == LABEL_NONE or str(thm).startswith(("none", "derived"))):
            return (f"R:shave-full-circuit: the document's label states qubits_status {qs[:60]!r} beside theorem {thm!r} "
                    f"({str(label.get('lean_qubits_status', ''))[:40]!r}): a figure no theorem covers is printed as certified")
    # DL18: under a kick form or banded QFTs the label names no theorem (`none (derived)`) and the figure is the plain
    # circuit's, `theorem_plain`; the run's certificate is the kick form's (where a statement covers it) or `derived`
    if isinstance(label, dict) and label.get("theorem") in KICK_PEAK_PILOT_NAMES:
        # G20: a plain kick-form board's named peak (pilot coverage): only on its own board, comparator and readout, the
        # plain variant, no band or driver, and beside its bridge; then read as a kick label (`theorem_plain`, the
        # headline the kick board's); its status is `shave_view`'s (derived until the key is promoted)
        pil = kick_peak_pilot(label, tree=tree, comparator=comparator, readout=readout, variant=variant,
                              lowerer=kick_lowerer)
        if not (kick and not driver and not tree_driver and pil["matches"] and pil["bridged"] and pil["kindMatches"]
                and (label["theorem"] not in TREE_VARIANT_KICK_PEAK_STAGED.values() or pil["promoted"])
                and (not band or KICK_PEAK_STAGED[label["theorem"]]["variant"] == "cut")):
            return (f"R:shave-full-circuit: the document's label cites {label['theorem']!r}"
                    + ("" if pil["bridged"] else " without its bridge") + ", and this row is not the configuration it "
                    "states (board, comparator, readout, one form on every scope)")
        label = {**label, "theorem": LABEL_NONE}
    named_tree_peak = bool(tree_driver and kick and isinstance(label, dict)
                           and label.get("theorem") in TREE_DRIVER_KICK_PEAKS)
    if isinstance(label, dict) and (label.get("theorem") == LABEL_NONE or named_tree_peak):
        if not (kick or band or tree_driver):
            return (f"R:shave-full-circuit: the document's label names no theorem ({LABEL_NONE}), and this row prices the "
                    "plain circuit")
        # lane G (G19): under a kick form the headline `qubits` / `lean_qubits` are the kick-form board's (held to the price
        # by `shave_view`, `kick_headline_check`); the plain circuit's figure moved to `qubits_plain` / `lean_qubits_plain`
        if tree_driver and kick and label.get("theorem_plain") in (None, LABEL_NONE):
            # M1 #18 (T-20jk): the tree's mixed run keeps the tree J5's plain theorem as `theorem_plain` (G20 printed it
            # lost: `treeShaveDriverDoc`'s `setFullBoardCert`; lane B's B20fit relabels)
            return ("R:shave-full-circuit: the document's label names no theorem and no theorem_plain: the tree J5's plain "
                    "theorem is lost from the tree's J5 + driver kick label")
        if tree_driver and kick and label.get("theorem_plain") not in TREE_PLAIN_THEOREMS:
            return (f"R:shave-full-circuit: the document's label names theorem_plain {label.get('theorem_plain')!r}, which is "
                    "not a tree lowerer's theorem (ofTreeShaved): a policy board's theorem states another circuit")
        plain = {k: label[f"{k}_plain"] for k in ("qubits", "lean_qubits") if label.get(f"{k}_plain") is not None}
        label = {**label, **plain, "theorem": label.get("theorem_plain")}
    elif kick or band:
        if isinstance(label, dict) and label.get("theorem") in LABEL_CIRCUITS and \
                LABEL_CIRCUITS[label["theorem"]][0] != "quotient":
            return (f"R:shave-full-circuit: the document's label is {label.get('theorem')!r}, a plain circuit's theorem, and "
                    f"this row prices the {'kick form' if kick else 'banded QFTs'}")
    # B20 (M1 group 2): the tree's J5 with the driver prints `derived` (no tree twin of P-AF21), its label the tree J5's
    # figure as `theorem_plain`: held as a kick form's is
    if certificate is None and (kick or band or tree_driver) and isinstance(label, dict):
        # a kick-form or banded document names its certificate (DL18); without one nothing says what covers the circuit
        return (f"R:shave-full-circuit: the document names no certificate for this row's "
                f"{'kick form' if kick else 'banded run'}")
    if certificate is not None and (kick or band or tree_driver):
        # M1 #18: J5 + the approximate-QFT driver in kick form or beside a band is `derived` (no theorem composes the driver
        # core with K5 or the band)
        # T-20jk (B20fit): the tree's mixed run may name D4tree's measured estimate where `TreeMenu.Eligible` holds (the
        # caller's `driver_certificate`, `shave_kick_scoped.tree_driver_kick_eligibility`)
        want = (DERIVED if comparator == "hybrid" and scaled_route != "A" else
                (driver_certificate or DERIVED) if driver else
                KICK_CERTIFICATES.get((comparator, readout)) if kick and not band and not tree and comparator != "quotient"
                and variant in (None, "plain") else
                TREE_KICK_CERTIFICATES.get((comparator, readout), DERIVED) if kick and not band and tree
                and not tree_driver and comparator != "quotient" and variant in (None, "plain") else
                # cross19: the quotient board's kick correctness is the price's own reading of its profile
                # (`shave_quotient.KICK_CORRECT_PROFILES`; a banded profile never inherits it)
                (quotient_certificate or DERIVED) if comparator == "quotient" and kick and not band else
                variant_kick_certificate(variant, readout, tree=tree, lowerer=kick_lowerer)
                if kick and not tree_driver and comparator == "hybrid" and (not band or variant == "cut") else DERIVED)
        # an older print names `derived` where the pin names a theorem (DL19's K2 tree twins, the quotient kick's P-Q5 C1): an
        # under-claim, priced as printed (derived)
        if certificate != want and not (kick and certificate == DERIVED and (tree or comparator == "quotient" or variant in ("flag", "cut"))):
            return (f"R:shave-full-circuit: the document's certificate is {certificate!r}, and this row's "
                    f"{'kick form' if kick else 'banded run' if band else 'tree driver run'} is certified by {want!r}")
        certificate = None                                       # held here; the plain circuit's name is not asked below
    if isinstance(label, dict) and label.get("qubits", 0) is None:
        return (f"R:shave-full-circuit: the document's label states no peak for this circuit ({label.get('design')!r}; "
                f"{label.get('scope')!r}), so the full-board row is not priced")
    if isinstance(label, dict) and label.get("theorem") in LABEL_BY_READOUT:
        label = dict(label)
        stated_r = LABEL_BY_READOUT[label["theorem"]].get(readout)
        lean = label.get("lean_qubits", label.get("qubits"))
        if comparator != "scratch" or stated_r is None or lean != stated_r or priced != stated_r:
            return (f"R:shave-full-circuit: the document's label states {lean!r} qubits ({label['theorem']}: J5 with the "
                    f"approximate-QFT driver, {readout} readout {stated_r!r}), and this route prices {priced:,}")
        if synthesis is not None and "synthesis" in label and label["synthesis"] != synthesis:
            return (f"R:shave-full-circuit: the document's label is for {label['synthesis']!r} synthesis, and this row is "
                    f"priced under {synthesis!r}")
        return None
    if not isinstance(label, dict) or label.get("theorem") not in LABEL_CIRCUITS:
        return f"R:shave-full-circuit: the document's qubit label {label!r} names no ancilla-free full-board theorem"
    # upstream #101 (Lean `AFLeafCharge.withCharge`): the label's qubits and strict qubits carry the signed-product leaf's
    # charge, stated in `signed_product_leaf.qubits`; it must be the run's charge priced here, and the rest is read without it
    sp = label.get("signed_product_leaf")
    if isinstance(sp, dict) or signed_charge is not None:
        got = sp.get("qubits") if isinstance(sp, dict) else None
        if got != signed_charge:
            return (f"R:shave-full-circuit: the document's signed-product leaf charge is {got!r}, and this route prices "
                    f"{signed_charge!r}")
        label = {**label, "qubits": label.get("qubits", 0) - got}
    theorem = label["theorem"]
    want_cmp, want_readout, stated = LABEL_CIRCUITS[theorem]
    if stated is None:
        stated = priced
    if variant is not None and LABEL_VARIANT.get(theorem, "plain") != variant:
        return (f"R:shave-full-circuit: the document's label is {theorem} (the {LABEL_VARIANT.get(theorem, 'plain')} AF "
                f"hybrid), and the row prices the {variant} one")
    if (want_cmp, want_readout) != (comparator, readout):
        return (f"R:shave-full-circuit: the document's label is {theorem} (the {CIRCUIT_NAMES[want_cmp]}, {want_readout} "
                f"readout), and the row asks for the {CIRCUIT_NAMES[comparator]} with the {readout} readout")
    lean = label.get("lean_qubits", label.get("qubits"))          # DL8: the theorem's value beside the MF-adjusted `qubits`
    if lean != stated or priced != stated:
        return (f"R:shave-full-circuit: the document's label states {lean!r} qubits ({theorem}: {stated:,}), "
                f"and this route prices the {CIRCUIT_NAMES[comparator]}, {readout} readout, at {priced:,}")
    # Lean 161f6a2e9 (COMPAT A2): the label names its synthesis (`AFSym.synthesisOf`: the leaf's method, else the design's
    # global one, else Ross-Selinger) and a `synthesis_ancilla` block (measured: fallback / mixed fallback, here or on a
    # design scope); an older label has only `mixed_fallback`. The label's synthesis is the row's, so a leaf printed as
    # Ross-Selinger (F1) is refused.
    if synthesis is not None and "synthesis" in label and label["synthesis"] != synthesis:
        return (f"R:shave-full-circuit: the document's label is for {label['synthesis']!r} synthesis, and this row is "
                f"priced under {synthesis!r}")
    sa = label.get("synthesis_ancilla")
    if isinstance(sa, dict):
        if label.get("qubits") != lean + sa.get("qubits", 0):
            return f"R:shave-full-circuit: the label's qubits {label.get('qubits')!r} are not lean_qubits + its synthesis ancilla"
        if measured is not None and bool(sa.get("measured")) != bool(measured):
            return (f"R:shave-full-circuit: the label's synthesis ancilla is {'' if sa.get('measured') else 'not '}measured, "
                    f"and this row's methods {'hold' if measured else 'hold no'} measured ancilla")
        if measured and priced_mf is not None and label["qubits"] != priced_mf:
            return (f"R:shave-full-circuit: the label's measured-synthesis figure is {label['qubits']:,} and this route derives "
                    f"{priced_mf:,} for the {CIRCUIT_NAMES[comparator]}")
    mf = label.get("mixed_fallback")
    if isinstance(mf, dict) and not isinstance(sa, dict):
        if label.get("qubits") != lean + mf.get("qubits", 0):
            return f"R:shave-full-circuit: the label's qubits {label.get('qubits')!r} are not lean_qubits + its MF ancilla"
        derived = str(label.get("qubits_status", "")).startswith("derived")
        if priced_mf is not None and derived and label["qubits"] != priced_mf:
            return (f"R:shave-full-circuit: the label's mixed-fallback figure is {label['qubits']:,} and this route derives "
                    f"{priced_mf:,} for the {CIRCUIT_NAMES[comparator]}")
    exp = label.get("exponent") if isinstance(label.get("exponent"), dict) else {}
    xw = exp.get("exponent_bits", label.get("exponent_width", label.get("xW")))
    if exponent_width is not None and xw is not None and xw != exponent_width:
        return (f"R:shave-full-circuit: the document's label is at exponent width {xw!r}, and this route prices "
                f"exponent width {exponent_width:,}")
    reg = exp.get("register_width")
    if exponent_width is not None and reg is not None and reg != (exponent_width if readout == "coherent" else 1):
        return (f"R:shave-full-circuit: the label's exponent register holds {reg!r} qubits, and the {readout} readout holds "
                f"{exponent_width if readout == 'coherent' else 1:,}")
    want_cert = ((TREE_VARIANT_CERTIFICATES if tree else VARIANT_CERTIFICATES).get((variant, readout))
                 if comparator == "hybrid" and variant in ("flag", "cut")
                 else (TREE_CERTIFICATES if tree else CERTIFICATES).get((comparator, readout)))
    if certificate is not None and certificate != want_cert and certificate not in PRINTED_CERTIFICATES.get(want_cert, ()):
        return (f"R:shave-full-circuit: the document's certificate is {certificate!r}, and the {CIRCUIT_NAMES[comparator]} "
                f"with the {readout} readout is certified by {want_cert}")
    return None


def _uniform_ptp_leaf(body):
    """Recognize only the three rectangular sweeps in the printed triple-product leaf.

    A sign guard can change the angle, never the operation or its operands. Check
    both arms, including the last-bit cases, before batching any iterations.
    """
    def bit(reg, index):
        return ('qubit', ('var', reg), ('var', index))

    def loop(index, width, inner):
        return ('loop', index, ('lit', 0), ('var', width), inner)

    def phase(node, regs, guards):
        if node[0] == 'cond':
            return node[1] in guards and phase(node[2], regs, guards) and phase(node[3], regs, guards)
        return node[:4] == ('op', 'CPhase', regs, ()) and node[4] is not None and not node[5]

    if body[0] != 'seq' or len(body[1]) != 3:
        return False
    triple, xz, yz = body[1]
    x, y, z = bit('x', 'i'), bit('y', 'j'), bit('z', 'd')
    cnot = ('op', 'CNOT', (x, y), (), None, ())
    guards = {('eq', ('add', ('var', i), ('lit', 1)), ('var', w)) for i, w in [('i', 'xw'), ('j', 'yw'), ('d', 'zw')]}
    if triple[0] != 'loop' or triple[4][0] != 'loop' or triple[4][4][0] != 'seq':
        return False
    inner = triple[4][4][1]
    if len(inner) != 3 or inner[1][0] != 'loop':
        return False
    rotation = inner[1][4]
    expected = ('seq', (cnot, loop('d', 'zw', rotation), cnot))
    if triple != loop('i', 'xw', loop('j', 'yw', expected)) or not phase(rotation, (y, z), guards):
        return False
    for sweep, index, width, reg in [(xz, 'i', 'xw', x), (yz, 'j', 'yw', y)]:
        if sweep[0] != 'loop' or sweep[4][0] != 'loop':
            return False
        rotation = sweep[4][4]
        allowed = {g for g in guards if g[-1][1] in (width, 'zw')}
        if sweep != loop(index, width, loop('d', 'zw', rotation)) or not phase(rotation, (reg, z), allowed):
            return False
    return True


def _referenced_params(template):
    """Keep every register mentioned by the parsed body, including child call arguments.

    A tap template receives whole operand registers alongside the individual bits
    it uses. Aliasing a bit with an unused operand cannot change the gate list.
    Width or angle variables with the same name only make this conservative.
    """
    names = set()
    pending = [template.body]
    while pending:
        expr = pending.pop()
        if len(expr) == 2 and expr[0] == 'var':
            names.add(expr[1])
        else:
            pending.extend(child for child in expr if isinstance(child, tuple))
    return tuple(i for i, name in enumerate(template.rParams) if name in names)


def _wire_aliases(registers):
    """Repeated positions, independent of the physical names of the qubits.

    Register lengths fix the boundaries of the active and reserve slices. A
    bijective renaming preserves every equality used by the resource counter.
    """
    first = {}
    aliases = []
    position = 0
    for reg in registers:
        for segment in (reg.active, reg.reserve):
            for wire in segment:
                previous = first.setdefault(wire, position)
                if previous != position:
                    aliases.append((position, previous))
                position += 1
    return tuple(aliases)


class Counter_:
    """Gate count of an IR template call by evaluating its control flow (no gate list is built): ir_v1's `Instantiator` for
    widths, registers and guards, ir_v1's own `_build` and `lowgate_resources` per op. Angles are never evaluated."""

    def __init__(self, doc, pp_law=None):
        ir_v1 = _ir()
        #: DL8's PTP document calls the PP dispatchers at literal widths without carrying them (`AFPTPCensus.docCount3`
        #: counts them at `AF.Rec.census`): `pp_law(controlled, wx, wz)` prices such a call.
        self.pp_law = pp_law
        self.ir = ir_v1
        self.inst = ir_v1.Instantiator(doc, ir_v1.Oracle())
        self.doc = doc
        self.memo: Dict[tuple, Dict[str, int]] = {}
        self.referenced = {}
        self.ops: set = set()

    @staticmethod
    def _add(a, b, m=1):
        for k, v in b.items():
            a[k] = a.get(k, 0) + m * v

    def _ptp_leaf(self, env, body):
        if set(env.w) != {'xw', 'yw', 'zw'} or set(env.r) != {'x', 'y', 'z'}:
            return None
        wires = set()
        for reg, value in env.r.items():
            width = env.w[reg + 'w']
            if not 0 < width <= value.width or not wires.isdisjoint(value.active):
                return None
            wires.update(value.active)
        if not _uniform_ptp_leaf(body):
            return None
        # The engine's CPhase decomposition depends on wire equality. With
        # disjoint inputs every iteration has the same cost, including sign bits.
        x, y, z = env.w['xw'], env.w['yw'], env.w['zw']
        first = self.ir._Env({**env.w, 'i': 0, 'j': 0, 'd': 0}, env.a, env.r, env.table)
        triple, xz, yz = body[1]
        inner = triple[4][4][1]
        out = {}
        self._add(out, self.node(first, inner[0]), 2 * x * y)
        self._add(out, self.node(first, inner[1][4]), x * y * z)
        self._add(out, self.node(first, xz[4][4]), x * z)
        self._add(out, self.node(first, yz[4][4]), y * z)
        return out

    def node(self, env, n) -> Dict[str, int]:
        ir_v1, inst = self.ir, self.inst
        tag = n[0]
        out: Dict[str, int] = {}
        if tag == "op":
            regs = [inst.r(env, x) for x in n[2]]
            nats = [inst.w(env, x) for x in n[3]]
            self.ops.add(n[1])
            leaves = inst._build(n[1], regs, nats, None if n[4] is None else Fraction(0), list(n[5]))
            return ir_v1.lowgate_resources(leaves)
        if tag == "seq":
            for b in n[1]:
                self._add(out, self.node(env, b))
            return out
        if tag == "adj":
            return self.node(env, n[1])
        if tag == "cond":
            return self.node(env, n[2] if inst.p(env, n[1]) else n[3])
        if tag == "loop":
            lo, hi = inst.w(env, n[2]), inst.w(env, n[3])
            for i in range(lo, max(lo, hi)):
                self._add(out, self.node(ir_v1._Env({**env.w, n[1]: i}, env.a, env.r, env.table), n[4]))
            return out
        if tag == "call":
            if n[1] == MISSING:
                _refuse("a dispatcher routes a call to shave_width_not_extracted")
            if self.pp_law is not None and n[1] in ("shave_product", "shave_cproduct") and n[1] not in self.doc.templates:
                wv = [inst.w(env, x) for x in n[2]]
                return dict(self.pp_law(n[1] == "shave_cproduct", *wv))
            t = self.doc.template(n[1])
            wv = [inst.w(env, x) for x in n[2]]
            rv = [inst.r(env, x) for x in n[4]]
            if (len(wv), len(n[3]), len(rv)) != (len(t.wParams), len(t.aParams), len(t.rParams)):
                _refuse(f"a call of {n[1]} has the wrong arity")
            # A controlled phase simplifies when both operands name the same wire.
            shape = tuple((len(r.active), len(r.reserve)) for r in rv)
            if t.name not in self.referenced:
                self.referenced[t.name] = _referenced_params(t)
            key = (n[1], tuple(wv), shape, _wire_aliases(rv[i] for i in self.referenced[t.name]))
            if key not in self.memo:
                callee = ir_v1._Env(dict(zip(t.wParams, wv)), {}, dict(zip(t.rParams, rv)), t.table)
                batched = self._ptp_leaf(callee, t.body) if n[1].startswith('shave_ptp_leaf_') else None
                self.memo[key] = self.node(callee, t.body) if batched is None else batched
            return dict(self.memo[key])
        _refuse(f"unknown IR node {tag!r}")

    def call(self, name: str, w: Dict[str, int], regs: Dict[str, Any]) -> Dict[str, int]:
        t = self.doc.template(name)
        env = self.ir._Env(dict(w), {}, dict(regs), t.table)
        got = self.node(env, t.body)
        return {k: int(got.get(k, 0)) for k in CHANNELS}


def _canon_regs(ir_v1, sizes: List[int], ctrl: bool) -> Dict[str, Any]:
    names = ("x", "z") if len(sizes) == 2 else ("x", "y", "z")
    out, q = {}, 0
    for nm, w in zip(names, sizes):
        out[nm] = ir_v1.ExtReg(tuple(range(q, q + w)))
        q += w
    if ctrl:
        out["ctrl"] = ir_v1.ExtReg((q,))
    return out


class _ArbitraryCoeff:
    """An angle oracle for sampled instantiation of a document whose counts do not depend on its weights (every `coeff` is a
    fixed rational): the gate structure is what is compared."""

    def __new__(cls):
        ir_v1 = _ir()

        class _O(ir_v1.Oracle):
            def coeff(self, l, m, table):
                return Fraction(1, 7)
        return _O()


#: Widths at which v2 dispatchers are fully instantiated by the engine's interpreter (`ir_v1.instantiate`): small enough to
#: build the gate list, and on both sides of a band threshold of the shipped references.
V2_SAMPLE_WIDTHS = ((12, 12), (45, 45), (60, 47))


def agreement_v2(document: Dict[str, Any], provider, *, roots=None, samples=V2_SAMPLE_WIDTHS) -> Dict[str, Any]:
    """`agreement` for `forshor.shave/v2`: the symbolic `shave_ir` parsed by ir_v1 (opaque functions limited to the engine's
    builtins), every census row's call counted through the dispatcher at its widths (`Counter_`) and required equal to the
    printed row AND to the law; then the dispatchers instantiated by ir_v1 at `V2_SAMPLE_WIDTHS` and compared with both the
    counter and the law; the qubit label recorded (it labels the full-board circuit: `full_circuit_check`)."""
    ir_v1 = _ir()
    if document.get("submitted_overflow") != "shave" or document.get("lowerer") != LOWERER:
        _refuse(f"the document does not name the ancilla-free lowerer {LOWERER}")
    if not isinstance(document.get("shave_ir"), dict) or not isinstance(document.get("shave_census"), list):
        _refuse("the document carries no shave_ir or no shave_census")
    try:
        doc = ir_v1.parse_doc(document["shave_ir"])
    except (ir_v1.IRv1Error, KeyError, TypeError, ValueError) as error:
        _refuse(f"shave_ir does not parse: {error}")
    builtin = set(ir_v1._ARITH)
    if set(doc.opaque) - builtin:
        _refuse(f"shave_ir names opaque functions {sorted(set(doc.opaque) - builtin)} beyond the engine's builtins")
    counter = Counter_(doc)
    rows, seen = [], set()
    for entry in document["shave_census"]:
        try:
            sig = (bool(entry["controlled"]), int(entry["wx"]), int(entry["wz"]))
            printed = {k: int(entry[k]) for k in CHANNELS}
        except (KeyError, TypeError, ValueError):
            _refuse(f"a malformed shave_census row {entry!r}")
        if entry.get("census_agrees") is False:
            _refuse(f"ForShor's own census check failed for {sig}")
        name = "shave_cproduct" if sig[0] else "shave_product"
        try:
            ir = counter.call(name, {"xw": sig[1], "zw": sig[2]}, _canon_regs(ir_v1, [sig[1], sig[2]], sig[0]))
        except ir_v1.IRv1Error as error:
            _refuse(f"{name}({sig[1]}, {sig[2]}) does not evaluate: {error}")
        law = _resources(provider.census(sig[1], sig[2], sig[0]))
        if ir != printed:
            _refuse(f"the IR counts {ir} for {sig}, and the document prints {printed}")
        if ir != law:
            _refuse(f"the IR counts {ir} for {sig}, and the ancilla-free gate law prices {law}")
        rows.append({"controlled": sig[0], "wx": sig[1], "wz": sig[2], **ir})
        seen.add(sig)
    for sig in roots or ():
        if tuple(sig) not in seen:
            _refuse(f"the document has no census row for the board's call {tuple(sig)}")
    if counter.ops - AF_OPS:
        _refuse(f"the phase-product templates use ops {sorted(counter.ops - AF_OPS)} outside the ancilla-free set")
    oracle = ShaveOracle(provider.lp)
    sampled = []
    for wx, wz in samples:
        for ctrl in (False, True):
            name = "shave_cproduct" if ctrl else "shave_product"
            regs = _canon_regs(ir_v1, [wx, wz], ctrl)
            try:
                leaves = ir_v1.instantiate(doc, name, oracle, w={"xw": wx, "zw": wz}, a={"phi": Fraction(1, 3)}, r=regs,
                                           fuel=10 ** 6)
                got = ir_v1.lowgate_resources(leaves)
                cnt = counter.call(name, {"xw": wx, "zw": wz}, regs)
            except ir_v1.IRv1Error as error:
                _refuse(f"{name}({wx}, {wz}) does not instantiate: {error}")
            law = _resources(provider.census(wx, wz, ctrl))
            if not (got == cnt == law):
                _refuse(f"{name}({wx}, {wz}) instantiates to {got}, counts {cnt}, and the law prices {law}")
            sampled.append(f"{name}({wx}, {wz})")
    sites = full_board_sites(doc, counter, provider)
    w1 = _quotient_w1(document["shave_ir"], doc.entry)
    return {"verified": True, "irCensusAgrees": True, "route": "shave", "schema": DOCUMENT_SCHEMA_V2,
            "claim": "counted-in-python-checked-against-lean-ir", "certificate": document.get("certificate"),
            "templates": len(doc.templates), "entry": doc.entry, "roots": rows, "sampled": sampled,
            "qubitLabel": document.get("qubit_label"), "fullBoardSites": sites,
            "certificateStatus": document.get("certificate_status"), "ppCertificate": document.get("pp_certificate"),
            # COMPAT #18: the J5 driver's printed record (`shave_aqft_driver.check_record` holds it to the price)
            **({"aqftDriver": document["aqft_driver"]} if "aqft_driver" in document else {}),
            # M1 #18: the banded families' printed record beside the driver (`shave_qft_band.check_record`)
            **({"qftBand": document["qft_band"]} if "qft_band" in document else {}),
            # lane Q: the quotient-stream board's W1 templates instantiated against the census (`shave_quotient.ir_agreement`)
            **({"quotientW1": w1} if w1 is not None else {}),
            # upstream #101: the product's charge on `pp_qubit_label` (`shave_signed_product.check_printed` holds it)
            **({"ppSignedProductLeaf": document["pp_qubit_label"]["signed_product_leaf"]}
               if isinstance(document.get("pp_qubit_label"), dict) and "signed_product_leaf" in document["pp_qubit_label"]
               else {})}


# ---------------------------------------------------------------------------------------------- the full board's sites
#
# A v2 document carries the full board's site templates beside the dispatchers: J5's `shave_using` / `shave_cusing`
# (`AF.stripUsingGate 1`) and `shave_qft`; the AF hybrid's (`HRSHybrid/ShaveTemplates.lean`) `shave_unsigned` /
# `shave_cunsigned`, `shave_ct` / `shave_ct_scaled`, `phase_gradient` and `shave_hybrid_core`. Each site template the
# document has is counted at every width the price uses it at (`Counter_`, canonical registers) and compared with the
# law's count of the same site; the hybrid core's calls and skeleton are read off its body at the board's widths and
# compared with the census the price walks (`hybrid_census.expected_sites`). Transforms are compared on the T channels
# (Toffoli, rz): their H and radix reversal are Clifford. A template the document lacks is reported as not checked.

T_CHANNELS = ("toffoli", "rz")
HYBRID_CORE = "shave_hybrid_core"
#: Lane B2's cut transforms in the hybrid core (`ShaveCutTemplates`): the census template and the printed one.
CUT_SITE_TEMPLATES = {"approx_qft": "shave_approx_ct", "leading_qft": "leading_qft", "classic_qft": "classic_qft"}
#: An odd stand-in modulus for reading the hybrid core's calls: N only enters its angles and the a = -M twiddles' angles.
CORE_N = 3


def _site_widths(provider):
    """(J5's unsigned macro sites {(controlled, x, z)} on unextended registers, the QFT widths) of the engine's reference
    run at the board's n."""
    fa = provider.fa
    core = fa.core(fa.HERO_N)
    macro, qft = set(), set()
    for site, _k in core.raw_sites:
        name = site[0][len("balanced_"):] if site[0].startswith("balanced_") else site[0]
        if name == "qft":
            qft.add(int(site[1]))
        else:
            macro.add((name == "cphase_product", int(site[1]) - 1, int(site[2]) - 1))
    return core, sorted(macro), sorted(qft)


def _count(counter, name, w, regs, channels=CHANNELS):
    ir_v1 = counter.ir
    try:
        got = counter.call(name, w, regs)
    except ir_v1.IRv1Error as error:
        _refuse(f"{name}{tuple(w.values())} does not evaluate: {error}")
    return {k: got[k] for k in channels}


def _static_calls(counter, name: str, w: Dict[str, int]):
    """(calls {(template, wArgs): count}, ops {op: count}) of one template's body read at widths `w` with no register and
    no angle evaluated: sequences, adjoints and loops (trip counts from the widths) only; a guard refuses."""
    ir_v1, inst = counter.ir, counter.inst
    t = counter.doc.template(name)
    calls, ops = Counter(), Counter()

    def walk(n, env, m):
        tag = n[0]
        if tag == "seq":
            for b in n[1]:
                walk(b, env, m)
        elif tag == "adj":
            walk(n[1], env, m)
        elif tag == "loop":
            lo, hi = inst.w(env, n[2]), inst.w(env, n[3])
            walk(n[4], env, m * max(0, hi - lo))
        elif tag == "call":
            calls[(n[1], tuple(inst.w(env, x) for x in n[2]))] += m
        elif tag == "op":
            ops[n[1]] += m
        else:
            _refuse(f"{name} has a {tag!r} node at its top level; its calls are read without registers")
    walk(t.body, ir_v1._Env(dict(w), {}, {}, t.table), 1)
    return calls, ops


def full_board_sites(doc, counter, provider) -> Dict[str, Any]:
    """The full board's site templates of a v2 document against the law (see above). Refuses on any difference."""
    from collections import Counter as _C
    from . import shave_law
    ir_v1 = counter.ir
    names = set(doc.templates)
    out: Dict[str, Any] = {"checked": [], "notInDocument": []}
    if not hasattr(provider, "using_census"):
        return out
    core, macro, qft = _site_widths(provider)
    bands, cfg = provider.bands, provider.cfg
    if {"shave_using", "shave_cusing"} <= names:
        for ctrl, a, b in macro:
            name = "shave_cusing" if ctrl else "shave_using"
            ir = _count(counter, name, {"xw": a, "zw": b}, _canon_regs(ir_v1, [a, b], ctrl))
            law = _resources(shave_law.strip_using(a, b, bands, cfg, ctrl))
            if ir != law:
                _refuse(f"{name}({a}, {b}) counts {ir}, and the square+strip law prices {law} (J5's site)")
            out["checked"].append(f"{name}({a}, {b})")
    else:
        out["notInDocument"].append("shave_using")
    if "shave_qft" in names:
        for w in qft:
            # the two one-qubit pools (`shave_qft_ext`: reserve slices of the register, i.e. ACTIVE one-qubit registers that
            # `ext` makes the halves' reserves)
            regs = {"r": ir_v1.ExtReg(tuple(range(w))), "xw": ir_v1.ExtReg((w,)), "zw": ir_v1.ExtReg((w + 1,))}
            ir = _count(counter, "shave_qft", {"w": w}, regs, T_CHANNELS)
            law = _resources(provider.qft_census(w)[0])
            if any(ir[k] != law[k] for k in T_CHANNELS):
                _refuse(f"shave_qft({w}) counts {ir}, and the law's twiddles price {law}")
            out["checked"].append(f"shave_qft({w})")
    else:
        out["notInDocument"].append("shave_qft")
    if HYBRID_CORE in names:
        from . import hybrid_census as hc
        from .shave_provider import HYBRID_PRODUCTS, hybrid_row_census
        w_ = dict(core.widths)
        d, w = w_["yW"], w_["workW"]
        calls, ops = _static_calls(counter, HYBRID_CORE, {"c": 1, "N": CORE_N, "d": d, "w": w})
        want = _C()
        step3 = getattr(provider, "hybrid_step3", hc.DEFAULT_STEP3)
        cuts = getattr(provider, "hybrid_cuts", None) or hc.EXACT
        for r in hc.grouped(hc.expected_sites(d, w, 0, balanced=False, cutoffs=cuts, step3=step3)):
            if r["template"] in HYBRID_PRODUCTS:
                key = ("shave_cunsigned" if r["template"] == "cphase_product" else "shave_unsigned",
                       (int(r["xw"]) - 1, int(r["zw"]) - 1))
            elif r["template"] == "scaled_qft":
                key = ("shave_ct_scaled", (int(r["xw"]), CORE_N))
            elif r["template"] in CUT_SITE_TEMPLATES:
                key = (CUT_SITE_TEMPLATES[r["template"]], (int(r["xw"]), int(r["t"])))
            else:
                key = ("shave_ct", (int(r["xw"]),))
            want[key] += r["perRound"]
        sk = hc.core_ops(d, w, step3)
        for g in sk["phase_gradient"]:
            want[("phase_gradient", (g["n"], CORE_N))] += g["calls"]
        if calls != want:
            _refuse(f"{HYBRID_CORE}'s calls at (d, w) = ({d}, {w}) are {dict(calls)}, and the price walks {dict(want)}")
        want_ops = {k: sk[k] for k in ("H", "X", "CNOT", "Toffoli") if sk[k]}
        if dict(ops) != want_ops:
            _refuse(f"{HYBRID_CORE}'s own gates are {dict(ops)}, and the price's skeleton is {want_ops}")
        for (name, wargs), _m in sorted(calls.items()):
            if name in ("shave_unsigned", "shave_cunsigned"):
                a, b = wargs
                ir = _count(counter, name, {"xw": a, "zw": b}, _canon_regs(ir_v1, [a, b], name == "shave_cunsigned"))
                law = _resources(provider.using_census(a, b, name == "shave_cunsigned"))
                channels = CHANNELS
            elif name in CUT_SITE_TEMPLATES.values():
                wn, t = wargs
                ir = _count(counter, name, {"w": wn, "t": t}, {"r": ir_v1.ExtReg(tuple(range(wn)))}, T_CHANNELS)
                tmpl = next(k for k, v in CUT_SITE_TEMPLATES.items() if v == name)
                law = _resources(hybrid_row_census(provider, {"template": tmpl, "xw": wn, "zw": 0, "t": t}))
                channels = T_CHANNELS
            elif name in ("shave_ct", "shave_ct_scaled"):
                wn = wargs[0]
                params = {"w": wn} if name == "shave_ct" else {"w": wn, "M": wargs[1]}
                ir = _count(counter, name, params, {"r": ir_v1.ExtReg(tuple(range(wn)))}, T_CHANNELS)
                law = _resources(hybrid_row_census(provider, {"template": "qft", "xw": wn, "zw": 0}))
                channels = T_CHANNELS
            else:
                n, _N = wargs
                ir = _count(counter, name, {"n": n, "N": _N}, {"r": ir_v1.ExtReg(tuple(range(n)))}, T_CHANNELS)
                law = {"toffoli": 0, "rz": n}
                channels = T_CHANNELS
            if any(ir[k] != law[k] for k in channels):
                _refuse(f"{name}{wargs} counts {ir}, and the AF hybrid's price counts {law}")
            out["checked"].append(f"{name}{wargs}")
        out["hybridCore"] = {"d": d, "w": w, "calls": len(calls), "ops": dict(ops)}
    return out


def check(document: Dict[str, Any], provider, *, roots=None, samples=V2_SAMPLE_WIDTHS) -> Dict[str, Any]:
    """The agreement of either document version (`forshor.shave/v1` per-width, `forshor.shave/v2` symbolic)."""
    if not isinstance(document, dict) or document.get("schema") not in DOCUMENTS:
        _refuse(f"the compiled document is not a {' or '.join(DOCUMENTS)} document")
    if document["schema"] == DOCUMENT_SCHEMA_V2:
        return agreement_v2(document, provider, roots=roots, samples=samples)
    return agreement(document, provider, roots=roots)


# ---------------------------------------------------------------------------------------------- the PTP document as printed

PTP_DOCUMENT_SCHEMA = "forshor.ptp-policy-submission/v1"
PTP_PP_LOWERER = "Shor.PhaseProductLowerer.ofPolicyShaved PolicySubmission.Policies.AfPp2048.policy.policy"
#: The widths at which a symbolic PTP document's entry is instantiated by the engine's interpreter.
PTP_SYMBOLIC_SAMPLES = (5, 12)
PTP_LOWERER = "Shor.PTP.AF.lower"


def ptp_agreement_printed(document: Dict[str, Any], provider, *, n: Optional[int] = None) -> Dict[str, Any]:
    """The ancilla-free PhaseTripleProduct document ForShor prints (`PTPPolicyMain`: the PTP policy document merged with
    `AFPTPIR.shaveJson`): `submitted_overflow`, `certificate`, `pp_lowerer` (the slice policy, AfPp2048 in ForShor), `pp_points`
    and `shave_ptp_ir`, whose entry `shave_ptp(xw, yw, zw)` routes to `shave_ptp_w<wx>_<wy>_<wz>_<flags>` templates (the PP
    children call the symbolic PP document). Checks: the slice policy is AfPp2048 (name and its concatenated point count), the
    IR parses with AF ops only, and the entry's count at the board's call (`Counter_`) equals the AF PTP law; the leaf-level
    templates are sampled through the engine's interpreter."""
    ir_v1 = _ir()
    dl8 = document.get("schema") == DOCUMENT_SCHEMA_V2 and document.get("policy_schema") == PTP_DOCUMENT_SCHEMA
    if not (document.get("schema") == PTP_DOCUMENT_SCHEMA or dl8) or document.get("submitted_overflow") != "shave":
        _refuse(f"the compiled document is not an ancilla-free {PTP_DOCUMENT_SCHEMA} document")
    if dl8 and document.get("lowerer") != PTP_LOWERER:
        _refuse(f"the document names the lowerer {document.get('lowerer')!r}, not {PTP_LOWERER}")
    if document.get("pp_lowerer") != PTP_PP_LOWERER:
        _refuse(f"the slices are lowered by {document.get('pp_lowerer')!r}, and this route prices them with AfPp2048 "
                f"({PTP_PP_LOWERER})")
    want_points = sum(2 * k - 1 for _th, k, _p in provider.pbands)
    if document.get("pp_points") != want_points:
        _refuse(f"pp_points is {document.get('pp_points')!r}, and AfPp2048 has {want_points} concatenated points")
    if not isinstance(document.get("shave_ptp_ir"), dict):
        _refuse("the document carries no shave_ptp_ir")
    try:
        doc = ir_v1.parse_doc(document["shave_ptp_ir"])
    except (ir_v1.IRv1Error, KeyError, TypeError, ValueError) as error:
        _refuse(f"shave_ptp_ir does not parse: {error}")
    if set(doc.opaque) - set(ir_v1._ARITH):
        _refuse(f"shave_ptp_ir names opaque functions {sorted(set(doc.opaque) - set(ir_v1._ARITH))}")
    if doc.entry != "shave_ptp":
        _refuse(f"shave_ptp_ir's entry is {doc.entry!r}, not shave_ptp")
    counter = Counter_(doc, pp_law=lambda ctrl, a, b: _resources(
        shave_law.call_child(a, b, True, True, provider.pbands, provider.cfg, ctrl)))
    n = provider.n if n is None else int(n)
    try:
        ir = counter.call("shave_ptp", {"xw": n, "yw": n, "zw": n}, _canon_regs(ir_v1, [n, n, n], False))
    except ir_v1.IRv1Error as error:
        _refuse(f"shave_ptp({n}, {n}, {n}) does not evaluate: {error}")
    if counter.ops - AF_OPS:
        _refuse(f"shave_ptp_ir uses ops {sorted(counter.ops - AF_OPS)} outside the ancilla-free set")
    law = _resources(provider.census(n))
    rows = document.get("shave_census")
    if dl8:
        if not (isinstance(rows, list) and len(rows) == 1):
            _refuse("the document's shave_census is not one row at the board's top call")
        row = rows[0]
        if (row.get("wx"), row.get("wy"), row.get("wz")) != (n, n, n) or row.get("census_agrees") is not True:
            _refuse(f"the shave_census row {({k: row.get(k) for k in ('wx', 'wy', 'wz', 'census_agrees')})} is not ForShor's "
                    f"agreed count at ({n}, {n}, {n})")
        printed = {k: row.get(k) for k in CHANNELS}
        if printed != law:
            _refuse(f"the document's census prints {printed} at ({n}, {n}, {n}), and the ancilla-free PTP law prices {law}")
    if ir != law:  # noqa: E501
        _refuse(f"shave_ptp_ir counts {ir} at ({n}, {n}, {n}), and the ancilla-free PTP law prices {law}")
    ptp_templates = [t for t in doc.templates if t.startswith("shave_ptp_w")]
    small = sorted(ptp_templates, key=lambda t: sum(int(v) for v in t.split("_w", 1)[1].split("_")[:3]))[:SAMPLES]
    oracle = _ArbitraryCoeff()
    sampled = []
    for name in small:
        wx, wy, wz = (int(v) for v in name.split("_w", 1)[1].split("_")[:3])
        regs = _canon_regs(ir_v1, [wx, wy, wz], False)
        try:
            got = ir_v1.lowgate_resources(ir_v1.instantiate(doc, name, oracle, w={}, a={"phi": Fraction(1, 3)}, r=regs,
                                                            fuel=10 ** 6))
        except ir_v1.IRv1Error as error:
            if counter.pp_law is not None and "unknown template shave_" in str(error):
                continue        # it calls the PP dispatchers the document does not carry: counted, not instantiated
            _refuse(f"{name} does not instantiate: {error}")
        if got != counter.call(name, {}, regs):
            _refuse(f"{name} instantiates to {got}, and its count is {counter.call(name, {}, regs)}")
        sampled.append(name)
    if not ptp_templates:
        # the symbolic document (DL10, `AFPTPSym`): parametric bodies; the entry itself is instantiated at small widths
        for m in PTP_SYMBOLIC_SAMPLES:
            regs = _canon_regs(ir_v1, [m, m, m], False)
            try:
                got = ir_v1.lowgate_resources(ir_v1.instantiate(doc, "shave_ptp", oracle, w={"xw": m, "yw": m, "zw": m},
                                                                a={"phi": Fraction(1, 3)}, r=regs, fuel=10 ** 7))
            except ir_v1.IRv1Error as error:
                _refuse(f"shave_ptp({m}, {m}, {m}) does not instantiate: {error}")
            cnt = counter.call("shave_ptp", {"xw": m, "yw": m, "zw": m}, regs)
            law = _resources(provider.census(m))
            if not (got == cnt == law):
                _refuse(f"shave_ptp({m}, {m}, {m}) instantiates to {got}, counts {cnt}, and the law prices {law}")
            sampled.append(f"shave_ptp({m}, {m}, {m})")
    return {"verified": True, "irCensusAgrees": True, "route": "shave", "board": "ptp", "schema": PTP_DOCUMENT_SCHEMA,
            "claim": "counted-in-python-checked-against-lean-ir", "certificate": document.get("certificate"),
            "slicePolicy": "AfPp2048", "templates": len(doc.templates), "ptpTemplates": len(ptp_templates),
            "roots": [{"wx": n, "wy": n, "wz": n, **ir}], "sampled": sampled,
            "documentForm": "dl8" if dl8 else "dl7", "lowerer": document.get("lowerer"),
            # PTPscope20 (#36 provenance): the printed label, the policy instance the certificate is cited for, and the
            # board check's theorem (its namespace names the checked policy); read by the PTP price (`shave_provider`)
            "label": {k: (document.get("qubit_label") or {}).get(k) for k in ("theorem", "lean_qubits", "lean_qubits_status")},
            "certificateInstance": document.get("certificate_instance"),
            "boardCheck": (document.get("board_check") or {}).get("theorem")
            if isinstance(document.get("board_check"), dict) else None}


# ---------------------------------------------------------------------------------------------- the tree document

TREE_DOCUMENT_SCHEMA = "forshor.shave-tree/v1"
#: The full board's entries (`AFTreeShorDoc`): J5 `shave_shor` / `shave_readout_round`, the hybrid `shave_shor_hybrid` /
#: `shave_hybrid_round`.
HYBRID_ENTRIES = ("shave_shor_hybrid", "shave_hybrid_round")
#: lane Q (COMPAT #12): the quotient-stream board's one round (`AFSym.Quotient.quotientDoc`), semiclassical only
QUOTIENT_ENTRY = "shave_quotient_readout_round"
MEASURED_ENTRIES = ("shave_readout_round", "shave_hybrid_round", QUOTIENT_ENTRY)
#: the tree's quotient board in kick form names its own lowerer (`AFTreeQuotient`: `ofTreeShaved P t` with Steps 3-4 = W1)
TREE_QUOTIENT_KICK_LOWERER = "Shor.AF.Quotient.quotientTreeSemiclassicalK"


def _quotient_w1(shave_ir, entry: str):
    """The W1 templates of a quotient-stream document against the census (`shave_quotient.ir_agreement`), or None for any
    other document."""
    if entry != QUOTIENT_ENTRY:
        return None
    from . import shave_quotient
    try:
        return shave_quotient.ir_agreement(shave_ir)
    except ValueError as error:
        _refuse(str(error).removeprefix("R:shave-ir: "))
TREE_LOWERER = "Shor.PhaseProductLowerer.ofTreeShaved"
TREE_CERTIFICATE = "TreePolicySubmission.orderFinding_correct_balanced_shave"


def tree_agreement(document: Dict[str, Any], provider, *, n: Optional[int] = None, samples=V2_SAMPLE_WIDTHS) -> Dict[str, Any]:
    """A tree's `.shave` document (`AFSymbolic.treeDocumentJson`: `shave_tree` / `shave_ctree` over one template per tree node
    and flavour, the policy's band bodies and dispatchers) against the tree law (`ShavedTreeProvider`, a tree context):
    schema, lowerer, the IR parsed with the engine's builtins only and AF ops only, both entries counted at the board's
    call (`Counter_`) = the law, and both instantiated by `ir_v1` at sample widths = the count = the law. The certificate is
    recorded (`orderFinding_correct_balanced_shave`: the balanced reference run, whose full board the route refuses)."""
    ir_v1 = _ir()
    if document.get("schema") != TREE_DOCUMENT_SCHEMA or document.get("submitted_overflow") != "shave":
        _refuse(f"the compiled document is not a {TREE_DOCUMENT_SCHEMA} document")
    if document.get("lowerer") != TREE_LOWERER:
        _refuse(f"the document names the lowerer {document.get('lowerer')!r}, not {TREE_LOWERER}")
    try:
        doc = ir_v1.parse_doc(document["shave_ir"])
    except (ir_v1.IRv1Error, KeyError, TypeError, ValueError) as error:
        _refuse(f"shave_ir does not parse: {error}")
    if set(doc.opaque) - set(ir_v1._ARITH):
        _refuse(f"shave_ir names opaque functions {sorted(set(doc.opaque) - set(ir_v1._ARITH))} beyond the engine's builtins")
    if doc.entry != "shave_tree" or "shave_ctree" not in doc.templates:
        _refuse(f"shave_ir's entries are not shave_tree / shave_ctree (entry {doc.entry!r})")
    counter = Counter_(doc)
    n = provider.n if n is None else int(n)
    roots = []
    for ctrl in (False, True):
        name = "shave_ctree" if ctrl else "shave_tree"
        ir = _count(counter, name, {"xw": n, "zw": n}, _canon_regs(ir_v1, [n, n], ctrl))
        law = _resources(provider.census(n, n, ctrl))
        if ir != law:
            _refuse(f"{name}({n}, {n}) counts {ir}, and the tree's ancilla-free law prices {law}")
        roots.append({"controlled": ctrl, "wx": n, "wz": n, **ir})
    if counter.ops - AF_OPS:
        _refuse(f"the tree's templates use ops {sorted(counter.ops - AF_OPS)} outside the ancilla-free set")
    oracle = _ArbitraryCoeff()
    sampled = []
    for wx, wz in samples:
        for ctrl in (False, True):
            name = "shave_ctree" if ctrl else "shave_tree"
            regs = _canon_regs(ir_v1, [wx, wz], ctrl)
            try:
                got = ir_v1.lowgate_resources(ir_v1.instantiate(doc, name, oracle, w={"xw": wx, "zw": wz},
                                                                a={"phi": Fraction(1, 3)}, r=regs, fuel=10 ** 6))
            except ir_v1.IRv1Error as error:
                _refuse(f"{name}({wx}, {wz}) does not instantiate: {error}")
            cnt = counter.call(name, {"xw": wx, "zw": wz}, regs)
            law = _resources(provider.census(wx, wz, ctrl))
            if not (got == cnt == law):
                _refuse(f"{name}({wx}, {wz}) instantiates to {got}, counts {cnt}, and the law prices {law}")
            sampled.append(f"{name}({wx}, {wz})")
    rec = {"verified": True, "irCensusAgrees": True, "route": "shave", "board": "pp", "schema": TREE_DOCUMENT_SCHEMA,
           "claim": "counted-in-python-checked-against-lean-ir", "ppCertificate": document.get("certificate"),
           "templates": len(doc.templates), "entry": doc.entry, "roots": roots, "sampled": sampled}
    # ppCertificate is the historical tree header (even on a kicked product), not the PP subview.
    if "pp_certificate" in document:
        rec["ppSubviewCertificate"] = document["pp_certificate"]
    # PREAUDIT M2 (T-16h): the tree's product charge on `pp_qubit_label` (#101), as on the policy board
    ppl = document.get("pp_qubit_label")
    if isinstance(ppl, dict) and "signed_product_leaf" in ppl:
        rec["ppSignedProductLeaf"] = ppl["signed_product_leaf"]
    # DL10: the tree record and the bands the lowerer uses, which must be the provider's (`AFRecords.treeRecord_binds`)
    if "raw" in document:
        raw = getattr(provider, "raw", None)
        if raw is not None and (document["raw"].get("tree") != raw.get("tree") or
                                [(b["threshold"], b["k"], b["points"]) for b in document["raw"]["bands"]] !=
                                [(b["threshold"], b["k"], b["points"]) for b in raw["bands"]]):
            _refuse("the document's tree record is not the tree being priced")
        rec["record"] = True
    if "bands" in document:
        printed = tuple((int(b["threshold"]), int(b["k"]), tuple(shave_law.parse_point(p) for p in b["point_order"]))
                        for b in document["bands"])
        if printed != tuple(provider.policy_bands):
            _refuse("the document's bands are not the tree's bands")
    fb = document.get("full_board")
    if isinstance(fb, dict) and "refused" in fb:
        rec["fullBoard"] = {"refused": fb["refused"]}
    elif isinstance(fb, dict):
        quotient = fb.get("entry") == QUOTIENT_ENTRY
        if fb.get("lowerer") != TREE_LOWERER and not (
                quotient and str(fb.get("lowerer", "")).startswith(TREE_QUOTIENT_KICK_LOWERER + " ")):
            _refuse(f"the tree's full board names the lowerer {fb.get('lowerer')!r}, not {TREE_LOWERER}")
        try:
            fdoc = ir_v1.parse_doc(fb["shave_ir"])
        except (ir_v1.IRv1Error, KeyError, TypeError, ValueError) as error:
            _refuse(f"the tree's full-board shave_ir does not parse: {error}")
        if set(fdoc.opaque) - set(ir_v1._ARITH):
            _refuse(f"the tree's full-board shave_ir names opaque functions {sorted(set(fdoc.opaque) - set(ir_v1._ARITH))}")
        sites = full_board_sites(fdoc, Counter_(fdoc), provider)
        rec["fullBoard"] = {"entry": fb.get("entry"), "circuit": fb.get("circuit"), "sites": sites,
                            "comparator": ("hybrid" if fb.get("entry") in HYBRID_ENTRIES else "quotient" if quotient
                                           else "scratch"),
                            "readout": "semiclassical" if fb.get("entry") in MEASURED_ENTRIES else "coherent",
                            **({"quotientW1": _quotient_w1(fb["shave_ir"], fb.get("entry"))} if quotient else {})}
        rec.update(qubitLabel=fb.get("qubit_label"), certificate=fb.get("certificate"),
                   certificateStatus=fb.get("certificate_status"))
        if isinstance(document.get("aqft_driver"), dict):
            if (fb.get("qubit_label") or {}).get("theorem") in TREE_DRIVER_KICK_PEAKS and any(
                    row.get(key) is not None for row in (document, fb)
                    for key in ("submitted_hybrid_approx_ct", "cut_ledger", "submitted_full_run")):
                _refuse("the tree driver kick peak requires the reference design without hybrid cuts")
            # T-20jk: the tree's J5 driver record (`treeShaveDriverDoc`), held to the price as the policy board's is
            # (`shave_aqft_driver.check_record`)
            rec["aqftDriver"] = document["aqft_driver"]
    # D4tree `FROM_D4TREE_NEGATION.md`: the printed raw record (`TreeDoc.raw c.policy`), kept verbatim for the strict reading
    # of `scratch_negation` (`shave_kick_scoped.one_qubit_negation`); the comparison above projects tree and bands only
    if isinstance(document.get("raw"), dict):
        rec["documentRaw"] = document["raw"]
    if "qft_band" in document:
        # the tree's banded driver run (T-20jb, D2tree's treeband cell): the printed band record, held to the bands priced
        # (`shave_qft_band.check_record`), as on the policy board
        rec["qftBand"] = document["qft_band"]
    return rec

"""The bit-sliced adder, v2: the pairs the v1 rule (`sliced_add_overlay`) refused by name and this module prices.

`sliced_add_overlay` is frozen and is wrapped here, never edited. Every shape it accepts is priced by its functions exactly as
before (the reduction oracle, `pytests/test_sliced_v2_reduction.py`, holds that byte for byte); this module only
(a) strips from a request the pairs it now prices before handing it to `sliced_add_overlay.check_request`, and (b) supplies the
three pieces v1 did not have: a PhaseTripleProduct board view, the catalyticB2 PhaseProduct-board ledger, and the tree
recursion's census (`tree_*` below).

THE RULE IS THE SAME. `addScaled dst src neg sh` is one adder of width `w2 - sh`; a shifted add saves `4 * sh` T on the
Toffoli-class currency, rotations and every qubit field are unchanged, and the saving is the engine's own price of the two
circuits (`sliced_add_overlay.op_saving`). What changes is WHERE the saving is read:

  * hybrid comparator, approximate-QFT driver, full-board primitive (D1, D2, D5): the overlays already price their
    sites through the provider they are handed (`pp_provider`); `sliced_add_overlay.SlicedProvider` gives them the sliced
    currency, so they subtract in the same currency as the coherent run. Nothing is re-derived: the pair is allowed.
  * the catalyticB2 PhaseProduct board (D5): `primitive_overlay` prices the block from its own schedule, so the block's
    arithmetic is corrected by the same board saving the single-product view was (T and the measurement channel).
  * a PhaseProduct leaf (rotations, cma; the uniform leaf is catalyticB2, above): the leaf prices rotation sites, which
    the option does not touch, on a view and a full run the option has already corrected, so its T carries the saving once.
  * the PhaseTripleProduct board (D4): `sliced_add_overlay.adjust_view` guards on the mode only because the saving was not
    qualified on three sides; the sides come from `tcost.bloqs.arity(P.mode)` in `board_levels`, so the view is corrected through
    a proxy that presents the single-product mode to the guard, and the two figures v1 never corrected on a triple view
    (`grid_leaf_cross_check`, `leaf_share`) are corrected here.

Every shape priced by this module's own paths carries the v2 annotation (`RULE`), whose `ruleSha256` is the fingerprint of this
file and of `sliced_add_overlay`. A shape v1 already accepted carries the v1 annotation, byte for byte.
"""
from __future__ import annotations

from hashlib import sha256
from pathlib import Path
from typing import Any, Dict, Optional

from . import pp_provider, sliced_add_overlay as sao

RULE = "sliced-shifted-add-v2"

#: The pairs this module prices (a request naming only these is priced; any other keeps its v1 refusal by name).
FREED = ("hybrid", "aqft", "full-primitive", "ptp")


def rule_fingerprint() -> str:
    """The fingerprint of the v2 rule: this file's bytes and the frozen v1 module's, in that order."""
    return sha256(Path(__file__).read_bytes() + sao.rule_fingerprint().encode("ascii")).hexdigest()


def is_b2(primitive: Any) -> bool:
    return isinstance(primitive, dict) and primitive.get("backend") == "catalytic-b2" and primitive.get("scope") == "pp"


#: The PhaseProduct primitives the option prices beside: catalyticB2's kick and adaptiveB3's probe. Both schedule the
#: table adders through the same call graph, so the sliced saving is the same arithmetic T under either.
PRICED_BACKENDS = ("catalytic-b2", "adaptive-b3")


def is_priced(primitive: Any) -> bool:
    return isinstance(primitive, dict) and primitive.get("backend") in PRICED_BACKENDS and primitive.get("scope") == "pp"


#: The PhaseProduct leaf forms the option prices beside: the leaf prices rotation sites (or, uniform, catalyticB2's kick
#: at each leaf site), the option the table adders; neither reads the other's currency, and every overlay reads the
#: sliced arithmetic through the provider and the corrected view it is handed (`correct_leaf` on the board's own block).
PRICED_LEAF_FORMS = ("rotations", "uniform", "cma")


def leaf_priced(leaf: Any) -> bool:
    """Whether `leaf` (a `phase_leaf.Leaf` or a compiled selection) is a well-formed leaf of a form the option prices beside;
    anything else, malformed included, keeps the v1 refusal by name."""
    if leaf is None:
        return False
    from .signed_product_leaf import leaf_of_selection
    from .phase_leaf import Leaf
    try:
        form = leaf.form if isinstance(leaf, Leaf) else getattr(leaf_of_selection(leaf), "form", None)
    except (ValueError, TypeError, AttributeError, KeyError):
        return False
    return form in PRICED_LEAF_FORMS


def check_request(sliced: Any, *, boards=(), tree: bool = False, hybrid: Any = None, aqft: Any = None, primitive: Any = None,
                  full_primitive: Any = None, fallback: Any = None, design: Any = None, leaf: Any = None) -> None:
    """`sliced_add_overlay.check_request` for every shape it refuses today less the pairs of `FREED`.

    Priced here: a hybrid, a driver or either PhaseProduct primitive (catalyticB2, adaptiveB3) on a PhaseProduct band
    policy, and a PhaseTripleProduct policy on its own board. A tree is passed on to v1 unchanged unless `TREE_PRICED`. Any
    other primitive (an unscoped one), a primitive on the PhaseTripleProduct board, a leaf of a form outside
    `PRICED_LEAF_FORMS`, a synthesis method and a phase step keep their v1 refusal."""
    boards_in = list(boards)
    boards = [b for b in boards_in if b != "ptp"] if not tree else boards_in
    if tree:
        sao.check_request(sliced, boards=boards, tree=not TREE_PRICED, hybrid=hybrid, aqft=aqft, primitive=primitive,
                          full_primitive=full_primitive, fallback=fallback, design=design, leaf=leaf)
        return
    # A catalyticB2 primitive is priced on the PhaseProduct board (a B2 file's own board, or the standalone route's: the same
    # block); the standalone route does not publish and `request.check_sliced_request` and the intake keep refusing it by name.
    sao.declared(sliced)
    if "ptp" in boards_in and (hybrid is not None or aqft is not None or full_primitive is not None):
        sao._refuse("R:sliced-ptp", "a PhaseTripleProduct policy takes the option alone")
    if primitive and "ptp" in boards_in:
        sao._refuse("R:sliced-primitive", "a primitive is not priced on the PhaseTripleProduct board under the option")
    if leaf is not None and "ptp" in boards_in:
        sao._refuse("R:sliced-leaf", "a PhaseProduct leaf is not priced on the PhaseTripleProduct board under the option")
    sao.check_request(sliced, boards=boards, tree=False, hybrid=None, aqft=None,
                      primitive=None if is_priced(primitive) else primitive,
                      full_primitive=None if is_priced(full_primitive) else full_primitive,
                      fallback=fallback, design=design, leaf=None if leaf_priced(leaf) else leaf)


def check_sliced_request(sliced: Any, *, policy: Any, pair: Any, hybrid: Any, primitive: Any, full_primitive: Any, aqft: Any,
                         aqft_hybrid: Any, fallback: Any, provider: Any, leaf: Any = None) -> None:
    """`request.check_sliced_request` less the pairs of `FREED`: a PhaseTripleProduct policy, the hybrid (with its cuts), the
    driver and either full-board primitive (catalyticB2, adaptiveB3). The standalone `primitive` (no catalyst-preparation words, never
    published), a leaf of a form the option does not price (`PRICED_LEAF_FORMS`), a synthesis method and a tree (unless
    `TREE_PRICED`) are refused by the v1 guard, by name."""
    from types import SimpleNamespace
    from . import request
    ptp = getattr(policy, "mode", pair) != pair
    request.check_sliced_request(
        sliced, policy=SimpleNamespace(mode=pair) if ptp else policy, pair=pair, hybrid=None if provider is None else hybrid,
        primitive=primitive, full_primitive=None if (provider is None and is_priced(full_primitive)) else full_primitive,
        aqft=None if provider is None else aqft, aqft_hybrid=None if provider is None else aqft_hybrid, fallback=fallback,
        provider=provider if provider is not None and not TREE_PRICED else None, leaf=None if leaf_priced(leaf) else leaf)
    if ptp and (hybrid is not None or aqft is not None or aqft_hybrid is not None or primitive or full_primitive is not None
                or fallback or leaf is not None):
        sao._refuse("R:sliced-ptp", "a PhaseTripleProduct policy takes the option alone")


def _restamp(ann: Dict[str, Any]) -> Dict[str, Any]:
    ann["rule"] = RULE
    ann["ruleSha256"] = rule_fingerprint()
    return ann


# ------------------------------------------------------------------------------------------------------------ the board view
def adjust_view(policy: Any, view: Dict[str, Any], sliced: Dict[str, str]) -> Dict[str, Any]:
    """`sliced_add_overlay.adjust_view` for a PhaseProduct view (called, unchanged) and for a PhaseTripleProduct view (corrected
    through a proxy, with the grid-leaf cross-check and the leaf share). Changes `view` in place and returns the annotation."""
    if view.get("mode") == "PhaseProduct":
        return sao.adjust_view(policy, view, sliced)
    if view.get("mode") != "PhaseTripleProduct":
        sao._refuse("R:sliced-ptp", f"mode {view.get('mode')!r}")
    proxy = dict(view)
    proxy["mode"] = "PhaseProduct"       # the guard only; `board_levels` reads the real mode and its three sides from `policy`
    old_t = view["T"]
    old_share = view.get("leaf_share")
    ann = _restamp(sao.adjust_view(policy, proxy, sliced))
    for key in ("T", "engine2_T", "agree", "gate_counts", "slicedAdd"):
        view[key] = proxy[key]
    saved = ann["savedT"]
    # the grid-leaf cross-check prices the same tables with a different leaf: the same adders, the same saving
    grid = view.get("grid_leaf_cross_check")
    if grid:
        grid["T"] = grid["T"] - saved
        grid["engine2_T"] = grid["engine2_T"] - saved
        total = sao._zero()
        for lv in sao.board_levels(policy, int(view["n"])):
            sao._add(total, lv.saving("board"))
        grid["and"] = int(grid["and"]) - int(total["and"])
        grid["toffoli"] = int(grid["toffoli"]) - int(total["and"] + total["toffoli"] + total["cswap"])   # the Toffoli class, as `tree_*` reads it
    if old_share is not None and old_t:
        view["leaf_share"] = old_share * old_t / view["T"]
    view["slicedAdd"] = ann
    return ann


# ------------------------------------------------------------------------------------------- the catalyticB2 PhaseProduct board
def correct_primitive(policy: Any, view: Dict[str, Any], primitive: Any) -> Dict[str, Any]:
    """Correct `view["primitive"]` (`primitive_overlay.project` on a PhaseProduct view the option has sliced) in place: the
    primitive's schedule prices each table adder through its own call graph, so the board saving (T and the measurement
    channel) is subtracted from `arithmeticT`, `rankedT`, the T of its own kind (`tDeterministic` or `tExpectedAdaptive`) and
    `arithmeticMeasurements`. Qubits, rotations and
    everything else are the primitive's own."""
    block = view["primitive"]
    if "slicedAdd" not in view:
        return block
    if not is_priced(primitive) or block.get("backend") != primitive.get("backend"):
        sao._refuse("R:sliced-primitive")
    total = sao._zero()
    for lv in sao.board_levels(policy, int(view["n"])):
        sao._add(total, lv.saving("board"))
    saved = int(total["T"])
    if saved != int(view["slicedAdd"]["savedT"]):
        sao._refuse("R:sliced-reference", "the primitive block's saving is not the view's")
    for key in ("arithmeticT", "rankedT", "tDeterministic", "tExpectedAdaptive"):
        if block.get(key) is not None:
            block[key] = block[key] - saved
    block["arithmeticMeasurements"] = int(block["arithmeticMeasurements"]) - int(total["measurement"])
    _restamp(view["slicedAdd"])          # a shape v1 refused: this module's own correction rides in the record, so its rule stamps it
    return block


# ------------------------------------------------------------------------------------------------------------------- the tree
#: A tree submission (`pp_provider.TreeProvider`) is priced under the option, beside the coherent run, the semiclassical readout
#: and the QFT design only (a hybrid, a driver, a primitive, a synthesis method, a leaf and a phase step stay refused). The tree is
#: the recursion `tree_overlay.TreeRun` walks, one table per call; the saving is read from the tables the tree's own nodes name:
#: `nodes x sides x (the per-op difference)` per node, exactly as `sliced_add_overlay.Census` reads a band policy's levels.
TREE_PRICED = True


#: Whether a sliced tree's Q keeps the label "kernel-checked for this tree" (`TreePolicyQubits.qubits`, `TreePolicyFullQubits.fullQubits`).
#: The kernel checked the circuit with the unsliced adders; the sliced one is a different circuit with the same peak, so the label
#: is withheld (the panel keeps the band policy's own: evaluated, not Lean-evaluated). Off by the owner's ruling (2026-12-08): a sliced
#: tree's Q is priced, not proved, and no record of a proof of the sliced circuit exists, so Table 13 carries no row that says otherwise.
SLICED_TREE_Q_PROVED = False


def tree_q_unproved(view: Dict[str, Any]) -> bool:
    return "slicedAdd" in view and not SLICED_TREE_Q_PROVED


def tree_levels(run: Any, node: Any, wx: int, wz: int, depth: int = 0, memo: Optional[Dict[Any, Any]] = None):
    """The `sliced_add_overlay.Level`s of the call on `(wx, wz)` lowered through `node`, as `TreeRun.cost` descends it: an
    explicit node is one level at its common child width (called once), its children at their own checkpoint widths; `bands`
    is the engine's chain from that width; a leaf is nothing. `depth` offsets the level index."""
    memo = {} if memo is None else memo
    key = (node if isinstance(node, str) else id(node), int(wx), int(wz), depth)
    if key in memo:
        return memo[key]
    if node == "bands":
        out = [sao.Level(depth + lv.level, lv.width, lv.nodes, lv.sides, lv.ops) for lv in sao.full_levels(run.LP, wx, wz)]
    else:
        step = None if node == "leaf" else run._step(node, wx, wz)
        if step is None:
            out = []
        else:
            table, child, children = step
            out = [sao.Level(depth, int(child), 1, 2, sao._shifted_ops(table))]
            for sub, width in zip(children, run._widths(table, wx, wz, child, len(children))):
                out += tree_levels(run, sub, width, width, depth + 1, memo)
    memo[key] = out
    return out


class TreeCensus(sao.Census):
    """`sliced_add_overlay.Census` over a tree's run: the levels of a call are the tree's own."""

    def __init__(self, run: Any):
        self.lp, self.run = None, run
        self._levels: Dict[Any, Any] = {}
        self._site: Dict[Any, Any] = {}
        self._memo: Dict[Any, Any] = {}

    def levels(self, a: int, b: int):
        key = (int(a), int(b))
        if key not in self._levels:
            self._levels[key] = tree_levels(self.run, self.run.at(*key), key[0], key[1], 0, self._memo)
        return self._levels[key]

    def call_saving(self, a: int, b: int) -> int:
        """The T saved by one phase-product call on `(a, b)` lowered through the tree the run chose for it."""
        return sum(lv.saving("full")["T"] for lv in self.levels(a, b))


def tree_census(run: Any) -> TreeCensus:
    """The run's census, kept on the run (a run is the unit of every cache it holds, and goes with it)."""
    if getattr(run, "_sliced_census", None) is None:
        run._sliced_census = TreeCensus(run)
    return run._sliced_census


def tree_total(pp: Any, core: Any, cen: "TreeCensus") -> Dict[str, int]:
    """The run's total saving by channel: every template call (Steps 1, 2, 4, 5 and every QFT twiddle), expanded as the
    engine's census does, times its count."""
    total = sao._zero()
    for site, k in core.raw_sites:
        for sub, m in pp.expand_sites(((site, 1),), core.balanced_doc, core.widths):
            sao._add(total, cen.site(*sub), k * m)
    return total


def _scan_run(pp: Any) -> Any:
    from . import tree_overlay
    run = pp.run
    return tree_overlay.TreeRun(run.policy, run._tree_at, run.key, run.narrow, spec=run.fa.HEADLINE.with_(negate=run.impl), scan=True)


def engine_reference_pp(raw: dict, n: int = 2048, delta: float = 0.01):
    """`(score_policy, live_peak_qubits)` of the bands of `raw`: what `tree_overlay.calibrate_pp(..., reference=)` compares with. Called by a
    test under an engine that prices sliced (`_sliced_oracle.engine_with_sliced_adders_v2`); nothing in the pipeline calls it."""
    from . import tree_overlay
    e = tree_overlay._eng()
    policy = tree_overlay.policy_of(raw)
    return e.score.score_policy(policy, n, delta), e.frontier.live_peak_qubits(policy, n)


def engine_reference_full(raw: dict, delta: float = 0.01):
    """`fullalg.price_full(policy, N, delta, detail=False)` of the bands of `raw` (see `engine_reference_pp`)."""
    from . import tree_overlay
    f = tree_overlay._full()
    return f.fa.price_full(tree_overlay.policy_of(raw), tree_overlay.N, delta, detail=False)


def tree_board_annotation(raw: dict, n: int, sliced: Dict[str, str]) -> Dict[str, Any]:
    """The option's annotation for a tree's PhaseProduct-board view (`tree_view.pp_view`): the saving of every explicit node and
    chain level of the walk, in the board's currency (channels, with the shift CNOTs)."""
    from . import tree_view
    declaration, source = sao.declared(sliced)
    policy, calls = tree_view.walk(raw, n)
    acc: Dict[Any, Any] = {}
    total = sao._zero()
    from forshor_qualtran import cost_conventions
    sides = cost_conventions.SIDES[policy.mode]
    for c in calls:
        if c[0] != "node":
            continue
        _, depth, _, _, table, child, _ = c
        lv = sao.Level(depth, int(child), 1, sides, sao._shifted_ops(table))
        sao._add(total, lv.saving("board"))
        for (sh, neg), cnt in lv.ops.items():
            row = acc.setdefault((depth, lv.width, sh, neg), [0, 0, 0])
            row[0] += 1
            row[1] += sides * cnt
            row[2] += sides * cnt * dict(sao.op_saving("board", lv.width, sh, neg))["T"]
    return _restamp(sao.annotation(declaration, source, total, sao._rows(acc)))


def adjust_coherent(pp: Any, full: Dict[str, Any], sliced: Dict[str, str]):
    """`sliced_add_overlay.adjust_full` for a tree's coherent result (`pp_provider._tree_coherent`: the run's T, its parts and the
    widths; it carries no usage rows, gate counts or cross-check tiers, which `tree_view.full_view` builds beside it). Every
    part is re-priced from the engine's own site cost less the tree's saving; rotations and every qubit field carry over.
    Returns `(adjusted, annotation)`; `full` is not modified."""
    import json
    sao._require_epoch()
    declaration, source = sao.declared(sliced)
    if full.get("route") != "tree" or full.get("width_rule") != "exact" or "parts" not in full:
        sao._refuse("R:sliced-reference", "the detailed coherent result of the tree's run is required")
    run = pp.run
    fa = run.fa
    cen = tree_census(run)
    out = json.loads(json.dumps(full))
    core = fa.core(int(full["n"]))
    negate, tpr = full["negate"], full["T_per_rotation"]
    sites = list(core.raw_sites)
    rows = [r for r in out["parts"] if r["site"] != "own"]
    if len(rows) != len(sites):
        sao._refuse("R:sliced-reference", "the parts are not the template's calls")
    total = sao._zero()
    for row, (site, k) in zip(rows, sites):
        old, saving = fa.cc.ZERO, sao._zero()
        for sub, m in pp.expand_sites(((site, 1),), core.balanced_doc, core.widths):
            old = old + pp.site_cost(sub, negate).scale(m)
            sao._add(saving, cen.site(*sub), m)
        old = old.scale(k)
        if row["T"] != old.base + old.rot * tpr or int(row["rotations"]) != old.rot:
            sao._refuse("R:sliced-reference", f"the part {row['part']!r} is not reproduced by the tree's own site costs")
        row["T"] = (old.base - saving["T"] * k) + old.rot * tpr
        sao._add(total, saving, k)
    saved_t = total["T"]
    out["T_base"] = int(full["T_base"]) - saved_t
    out["T"] = out["T_base"] + int(full["rotations"]) * tpr
    for r in out["parts"]:
        r["share"] = r["T"] / out["T"] if out["T"] else 0.0
    if out.get("trial_count") is not None:
        out["end_to_end"] = out["trial_count"] * out["T"]
    roots = cen.roots(((s, k) for s, k in sao._expanded_sites(pp, core)))
    ann = _restamp(sao.annotation(declaration, source, total, cen.per_level(roots, "full")))
    out["slicedAdd"] = ann
    return out, ann


def adjust_census(pp: Any, census: Dict[str, Any]) -> None:
    """Correct, in place, what `tree_overlay.full_census` reports beside the run's T (the gate counts and the cross-check tiers),
    by the same saving as `adjust_coherent`: the Lean grid leaf tier prices the same adders, the scanned-width tier the same adders at its
    own widths, the literal Lean tier is Lean's own resource model and is left as it is."""
    run = pp.run
    fa = run.fa
    cen = tree_census(run)
    total = tree_total(pp, fa.core(2048), cen)
    census["gate_counts"] = {c: int(v) - total.get(c, 0) for c, v in census["gate_counts"].items()}
    g = census["gate_counts"]
    census["toffoli"] = g["and"] + g["toffoli"] + g["cswap"]
    census["cnot"], census["clifford"] = g["cnot"], g["clifford"]
    tier = census["cross_checks"]["lean_grid_leaf"]
    tier["T_base"] = int(tier["T_base"]) - int(total["T"])
    tier["T"] = tier["T_base"] + int(tier["rotations"]) * tier["T_per_rotation"]
    census["lean_grid_leaf_T"] = tier["T"]
    scan_run = _scan_run(pp)
    cs = fa.core_scan(2048)
    scan_cen = tree_census(scan_run)
    scan = sao._zero()
    for sub, m in run.f.pr.expand_sites(scan_run.holder, cs.raw_sites, cs.balanced_doc, cs.widths):
        sao._add(scan, scan_cen.site(*sub), m)
    tier = census["cross_checks"]["forshor_scan_ir"]
    tier["T_base"] = int(tier["T_base"]) - int(scan["T"])
    tier["T"] = tier["T_base"] + int(tier["rotations"]) * tier["T_per_rotation"]


def adjust_usage(pp: Any, usage: Any) -> None:
    """Correct `tree_view.full_view`'s usage rows (one per distinct root, `T` priced by the tree's own site cost)."""
    cen = tree_census(pp.run)
    for u in usage:
        u["T"] = u["T"] - cen.site(u["site"], u["xw"], u["zw"])["T"] * u["count"]
    pp_t = sum(u["T"] for u in usage) or 1.0
    for u in usage:
        u["share"] = u["T"] / pp_t


class SlicedTreeProvider(pp_provider.PhaseProduct):
    """A tree provider whose site and QFT costs are the sliced currency: the readout and the QFT design, which re-derive a QFT or a
    phase-product site from the provider, read the same prices `adjust_coherent` put in the coherent run
    (`sliced_add_overlay.SlicedProvider`'s role for a band policy). Everything else is the base provider's."""

    route = "tree"

    def __init__(self, base: Any, sliced: Optional[Dict[str, str]] = None):
        if isinstance(base, SlicedTreeProvider):
            base = base.base
        if getattr(base, "route", None) != "tree":
            sao._refuse("R:sliced-reference", "a sliced tree provider wraps a tree")
        self.base, self.sliced = base, sliced
        self._census = tree_census(base.run)

    def __getattr__(self, name: str) -> Any:
        if name in ("base", "sliced", "_census"):
            raise AttributeError(name)
        return getattr(self.base, name)

    def __eq__(self, other: Any) -> bool:
        return isinstance(other, SlicedTreeProvider) and self.base == other.base

    def __hash__(self) -> int:
        return hash(("sliced", self.base))

    def coherent(self, delta: float) -> Dict[str, Any]:
        if self.sliced is None:
            raise ValueError("this provider was not given a declaration")
        return adjust_coherent(self.base, self.base.coherent(delta), self.sliced)[0]

    def qft_cost(self, w: int, spec: Any) -> Any:
        if spec is not None and (spec.adder != "qualtran" or spec.negsrc != "subtract"):
            raise ValueError("the bit-sliced adder is priced on the Qualtran adders with a negated source as one Subtract only")
        legacy = self.base.qft_cost(w, spec)
        return type(legacy)(legacy.base - self._census.site("qft", int(w), 0)["T"], legacy.rot)

    def site_cost(self, site: Any, negate: str) -> Any:
        legacy = self.base.site_cost(site, negate)
        name, a, b = site
        return type(legacy)(legacy.base - self._census.site(name, int(a), int(b))["T"], legacy.rot)


def _delegate(name: str):
    def method(self, *args, **kwargs):
        return getattr(self.base, name)(*args, **kwargs)
    method.__name__ = name
    return method


for _name in ("to_json", "export_view", "panel", "readout_evidence", "reserve_need", "qft_workspace_need", "peak_reserve",
              "site_peak", "qft_peak", "phase_peaks", "expand_sites", "expand_balanced", "leaf_census", "standalone_schedule"):
    setattr(SlicedTreeProvider, _name, _delegate(_name))


def wrap(policy: Any, sliced: Optional[Dict[str, str]] = None) -> Any:
    """The sliced provider of a band policy (`sliced_add_overlay.wrap`) or of a tree (`SlicedTreeProvider`)."""
    base = pp_provider.of(policy) if getattr(policy, "route", None) != "tree" else policy
    if getattr(base, "route", None) == "tree" or isinstance(base, SlicedTreeProvider):
        return SlicedTreeProvider(base, sliced)
    return sao.wrap(policy, sliced)


def adjust_full(policy: Any, full: Dict[str, Any], sliced: Dict[str, str]):
    """`sliced_add_overlay.adjust_full` for a band policy, `adjust_coherent` for a tree."""
    base = policy.base if isinstance(policy, SlicedTreeProvider) else policy
    if getattr(base, "route", None) == "tree":
        return adjust_coherent(base, full, sliced)
    return sao.adjust_full(policy, full, sliced)

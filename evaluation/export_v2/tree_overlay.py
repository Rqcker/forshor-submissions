"""Price a tree submission on the frozen engine's primitives: the PhaseProduct board and the full order-finding run.

An OVERLAY, like `qft_overlay` and `readout_overlay`: nothing under `evaluation/engine` changes (any edit there moves the
epoch), and nothing here changes a price the engine already publishes. The engine walks a CHAIN: one table per level,
chosen by width, every child identical. A tree chooses the table per call, so this module prices it with the engine's own
functions for everything that carries a number and only the recursion new:

  PhaseProduct board (`price_pp`), one signed phase product on two n-bit operands:

    cost(leaf, w)              = leaf_cost(w, w)                                   (engine: digital-product leaf)
    cost(bands, w)             = the engine's own chain from width w                (engine: policy.step, level_cost)
    cost(node T children, w)   = level_cost(T, W) + sum over checkpoints l of cost(children[l], c_l)
    peak(node T children, w)   = 2 * max(0, k*W - w) + max(max_l peak(children[l], c_l), scratch(T))

  with W = T.child_width(w, "exact") the common working width and c_l the checkpoint width of child l
  (`tree_route.narrow`, ForShor `Tree.checkpointWidth`): each child is priced at its own width, so siblings take
  different subtrees and need not share an arity. `bands` is the engine's recursion at the common width. A node whose
  band is missing, whose arity is not 2k - 1, or whose table does not shrink the operands is a leaf, as in ForShor's
  planner. Q is the live peak 2n + extra, the number ForShor proves for the submission
  (`Tree.signedPhaseProductQubitsF`, checked per submission by `tree_route.verify`).

  Full board (`price_full`): the engine's census of the reference run (`PolicyShorCore.raw_sites`, expanded by
  `expand_sites` with the tree's reserve recurrence deciding the balanced splits), the tree applied from its root at
  every phase-product call (Steps 1, 2, 4, 5 and every QFT twiddle), Q the static layout `layout_qubits` and the live
  peak beside it. The live peak is the balanced reference circuit's, which ForShor certifies
  (`TreePolicySubmission.orderFinding_correct_balanced`) and whose peak the kernel checks per submission
  (`TreePolicyFullQubits.fullQubits`, `full_peak_extras`).

`calibrate_pp` and `calibrate_full` check the claim that matters: on the tree `bands`, and on the same policy written
out as explicit nodes at the common width, this recursion returns exactly what the engine's `score_policy` /
`live_peak_qubits` and `price_full` return. The price is a formula evaluated in Python. It is not proved.
"""
from __future__ import annotations

import sys
from collections import Counter
from functools import lru_cache
from pathlib import Path

from . import engine as _engine

_EVALUATION = Path(__file__).resolve().parents[1]
if str(_EVALUATION) not in sys.path:
    sys.path.insert(0, str(_EVALUATION))

from tree_route import narrow as narrowing  # noqa: E402
from tree_route.mirror import OPS, parse_tree  # noqa: E402

N = 2048
RULE = "tree-overlay-v1"
MODEL_PP = {"id": "tree-site/v2", "board": "pp", "engine": "evaluation/engine (the epoch's engineRevision)",
            "leaf": "digital product (Qualtran Product, CAdd sign folds, 2w rotations)",
            "adder": "Qualtran Add at the common working width; negated source as one Subtract",
            "children": "explicit nodes call child l at its checkpoint width; bands at the common width",
            "negation": "oneQubit", "widths": "exact",
            "qubits": "live peak: 2n + activated chunk growth + max(child peak, scratch), children sharing one pool",
            "currency": "T = 4*(Toffoli + And) + R*(3.075*log2(1/eps) + 0.86), eps = 0.5*delta/R"}
MODEL_FULL = {"id": "tree-site-full/v2", "board": "full", "engine": MODEL_PP["engine"],
              "census": "PolicyShorCore.raw_sites, balanced calls expanded by expand_sites with reserves from "
                        "Tree.reserveNeed; QFT twiddles (left+1, right+1) at every split",
              "tree": "applied from its root at every phase-product call of the run",
              "children": MODEL_PP["children"], "negation": "oneQubit", "widths": "exact",
              "qubits": "static layout allocateReferenceLayout with Tree.reserveNeed (evaluated, not proved)",
              "qubits_peak": "live peak of the balanced reference circuit (orderFindingQubitsU with the tree's peak "
                             "recurrence), kernel-checked per submission: TreePolicyFullQubits.fullQubits",
              "currency": MODEL_PP["currency"] + ", R the whole run's"}


class EngineUnavailable(RuntimeError):
    pass


@lru_cache(maxsize=1)
def _eng():
    """The engine's pricing modules. `export_v2.engine.load` binds the vendored Qualtran first."""
    loaded = _engine.load()
    fullalg_dir = loaded.engine_dir / "fullalg"
    if str(fullalg_dir) not in sys.path:
        sys.path.insert(0, str(fullalg_dir))
    import sto_currency
    import tcost.score as score
    from forshor_qualtran import cost_conventions
    from l2q_full import policy_peak
    from site_engine import frontier

    class Engine:
        pass

    e = Engine()
    # The loader's view of the engine's tables, not the engine's module: its `Table.from_json` keeps `frac +-1` (`unit_points.py`),
    # which `policy_of` below spells as "1/1" or "-1/1". The module's own reader collapses those into `int +-1`, and a table
    # that consumes `Point.frac (-1)` (accepted by Lean) is then refused at the policy stage.
    e.tables, e.score, e.cc, e.currency, e.peak, e.frontier = (loaded.tables, score, cost_conventions, sto_currency,
                                                                 policy_peak, frontier)
    return e


def _op(op: list) -> dict:
    name = OPS[op[0]][0]
    if name == "addScaled":
        return {"op": name, "dst": op[1], "src": op[2], "negSrc": bool(op[3]), "shift": op[4]}
    if name in ("shiftL", "shiftR"):
        return {"op": name, "i": op[1], "n": op[2]}
    return {"op": name, "i": op[1]}


def _point(point) -> str:
    """A point in the site's spelling, as `intake_v2._point` writes it (`frac m` is 1/m, `frac 0` is infinity)."""
    reciprocal, value = point
    if not reciprocal:
        return str(value)
    return "inf" if value == 0 else f"{1 if value > 0 else -1}/{abs(value)}"


def policy_of(raw: dict):
    """The engine's `Policy` for the bands of a printed tree submission (exact widths)."""
    e = _eng()
    bands = tuple(e.tables.Band(int(band["threshold"]), e.tables.Table.from_json(
        {"mode": e.tables.PAIR, "k": band["k"], "point_order": [_point(p) for p in band["points"]],
         "operations": [_op(op) for op in band["ops"]]})) for band in raw["bands"])
    return e.tables.Policy(mode=e.tables.PAIR, name="tree-bands", bands=bands, widths="exact")


def _require_board_options(raw: dict) -> None:
    # freeing:I1 begin
    # The scratch negation is priced on the PhaseProduct board (`price_pp`, `negation_overlay`); the full board refuses it by name
    # (`price_full`, and `TreeRun`'s impl guard in `pp_provider`).
    if not raw["exact_widths"]:
    # freeing:I1 end
        raise ValueError("the boards price the exact width rule with the one-qubit negation only")


def _scratch(table) -> int:
    kinds = {op[0] for op in table.ops}
    return 1 if ("negate" in kinds or "addScaled" in kinds) else 0


# freeing:D3 begin
def _slice_level(total, table, child, nodes):
    """`total` less the sliced-adder saving of `nodes` nodes of `table` at child width `child` (`sliced_v2`)."""
    from . import sliced_add_overlay as sao
    saving = sao.Level(0, int(child), int(nodes), 2, sao._shifted_ops(table)).saving("full")["T"]
    return type(total)(total.base - saving, total.rot)
# freeing:D3 end


def price_pp(raw: dict, n: int, deltas, narrow: bool = True, sliced: bool = False) -> dict:
    """PhaseProduct-board price of one signed phase product on two n-bit operands under the tree in `raw`.

    `narrow=True` is ForShor's lowering: an explicit node calls child l at its checkpoint width. `narrow=False` gives
    every child the common width (the engine's recursion; used to calibrate).

    `sliced` (freeing:D3; False changes nothing) prices every shifted `addScaled` as one adder of width `w2 - sh`
    (`sliced_v2`): each level's T is less the saving of the table's shifted ops at the child width."""
    _require_board_options(raw)
    e = _eng()
    cc = e.cc
    policy = policy_of(raw)
    tree = parse_tree(raw["tree"])
    memo: dict = {}

    def bands_from(w):
        total, peak_levels, nodes = cc.ZERO, [], 1
        while True:
            step = policy.step(w)
            if step is None:
                total = total + cc.leaf_cost(w, w, "product").scale(nodes)
                return total, e.peak.chain_peak_extra(peak_levels, 2, "gidney_circuit"), nodes
            table, child = step
            total = total + cc.level_cost(cc.census_key(table), child, cc.SITE, 2).scale(nodes)
            # freeing:D3 begin
            if sliced:
                total = _slice_level(total, table, child, nodes)
            # freeing:D3 end
            kinds = {op[0] for op in table.ops}
            peak_levels.append((w, table.k, child, "negate" in kinds, "addScaled" in kinds))
            nodes *= 2 * table.k - 1
            w = child

    def walk(node, w):
        """(cost, extra live qubits at the peak, leaf calls, explicit steps) for `node` on w-bit operands."""
        key = (node if isinstance(node, str) else id(node), w)
        if key in memo:
            return memo[key]
        if node == "bands":
            total, peak, leaves = bands_from(w)
            result = (total, peak, leaves, 0)
        else:
            table = None
            if node != "leaf":
                _, band, children = node
                if band < len(policy.bands) and len(children) == 2 * policy.bands[band].table.k - 1:
                    table = policy.bands[band].table
                    child = table.child_width(w, "exact")
                    if not child < w:
                        table = None
            if table is None:
                result = (cc.leaf_cost(w, w, "product"), 0, 1, 0)
            else:
                total = cc.level_cost(cc.census_key(table), child, cc.SITE, 2)
                # freeing:D3 begin
                if sliced:
                    total = _slice_level(total, table, child, 1)
                # freeing:D3 end
                peak, leaves, steps = 0, 0, 1
                widths = narrowing.checkpoint_widths(table, w, w, child) if narrow else [child] * len(children)
                for sub, width in zip(children, widths):
                    c, p, l, s = walk(sub, width)
                    total, peak, leaves, steps = total + c, max(peak, p), leaves + l, steps + s
                result = (total, 2 * max(0, table.k * child - w) + max(peak, _scratch(table)), leaves, steps)
        memo[key] = result
        return result

    total, extra, leaves, steps = walk(tree, n)
    qubits = 2 * n + extra
    rows = []
    for delta in deltas:
        per_rotation = e.currency.ts_per_rotation(delta, total.rot) if total.rot else 0.0
        t = total.base + total.rot * per_rotation
        rows.append({"delta": delta, "T": t, "t_without_rotations": total.base, "rotations": total.rot,
                     "ts_per_rotation": per_rotation, "qubits": qubits, "score": qubits * t})
    result = {"model": MODEL_PP["id"], "rule": RULE, "n": n, "t_without_rotations": total.base, "rotations": total.rot,
              "leaf_calls": leaves, "explicit_steps": steps, "qubits": qubits, "qubits_extra": extra, "priced": rows}
    # freeing:I1 begin
    if raw["scratch_negation"]:                        # the one-qubit price above, repriced under the scratch negation
        from . import negation_overlay
        result = negation_overlay.adjust_price_pp(raw, n, result, narrow)
    # freeing:I1 end
    return result


def explicit_tree(policy, n: int, depth: int):
    """The policy's own recursion from width n, written out as nodes for `depth` levels, then `bands`."""
    def build(w, levels):
        step = policy.step(w)
        if step is None:
            return "leaf"
        if levels == 0:
            return "bands"
        table, child = step
        band = next(i for i, b in enumerate(policy.bands) if b.table is table)
        sub = build(child, levels - 1)
        return ("node", band, [sub] * (2 * table.k - 1))

    return build(n, depth)


def flatten(node) -> list:
    """The preorder encoding of a nested tree ('leaf', 'bands' or ('node', band, [children]))."""
    if node == "leaf":
        return [0]
    if node == "bands":
        return [1]
    _, band, children = node
    out = [2, band, len(children)]
    for child in children:
        out.extend(flatten(child))
    return out


def calibrate_pp(raw: dict, n: int = N, delta: float = 0.01, sliced: bool = False, reference=None) -> dict:
    """This module against the engine's own answers for the bands of `raw` as a policy: `agree` is exact equality of
    T, qubits and leaf calls on the tree `bands` and on the policy written out as explicit nodes to every depth.

    `sliced` (freeing:D3): the same comparison with every shifted `addScaled` priced as one adder, against an engine that does
    so: `reference` is then that engine's `(score_policy result, live_peak_qubits)` (`sliced_v2.engine_reference_pp`, computed by the
    caller under `pytests/_sliced_oracle.engine_with_sliced_adders_v2`), and `agree` says the overlay on the UNMODIFIED engine
    equals that engine."""
    e = _eng()
    policy = policy_of(raw)
    # freeing:D3 begin
    reference, reference_qubits = reference if reference is not None else (e.score.score_policy(policy, n, delta),
                                                                           e.frontier.live_peak_qubits(policy, n))
    # freeing:D3 end
    as_bands = price_pp(dict(raw, tree=[1]), n, [delta], sliced=sliced)       # freeing:D3
    depth = reference["recursion_depth"]
    results = {"engine": {"T": reference["t_count"], "qubits": reference_qubits,
                          "leaf_calls": reference["leaf_calls"], "depth": depth},
               "bands": {"T": as_bands["priced"][0]["T"], "qubits": as_bands["qubits"],
                         "leaf_calls": as_bands["leaf_calls"]},
               "explicit": []}
    for levels in range(1, depth + 1):
        explicit = price_pp(dict(raw, tree=flatten(explicit_tree(policy, n, levels))), n, [delta], narrow=False, sliced=sliced)  # freeing:D3
        results["explicit"].append({"levels": levels, "T": explicit["priced"][0]["T"], "qubits": explicit["qubits"],
                                    "leaf_calls": explicit["leaf_calls"]})
    rows = [results["bands"], *results["explicit"]]
    results["agree"] = all(row["T"] == reference["t_count"] and row["qubits"] == reference_qubits
                           and row["leaf_calls"] == reference["leaf_calls"] for row in rows)
    return results


# ---------------------------------------------------------------- the full order-finding board

@lru_cache(maxsize=1)
def _full():
    """The full-board half of the engine."""
    _eng()
    import attrs
    from l2q_full import cost_conventions as cc
    from l2q_full import policy_peak as ppk
    from l2q_full import policy_shor_price as pr
    from l2q_full.bloqs import policy_phase_product as ppp
    from site_engine import fullalg as fa
    import sto_currency as sc

    class Full:
        pass

    f = Full()
    f.attrs, f.cc, f.ppk, f.pr, f.ppp, f.fa, f.sc = attrs, cc, ppk, pr, ppp, fa, sc
    return f


class _TreeNeed:
    """Stands where the engine expects a policy and only asks it for reserves (`layout_need`, `layout_qubits`,
    `expand_sites`): `reserve_need` is the tree's recurrence. Equal keys mean equal answers, so the engine's caches,
    which are keyed by the policy object, stay bounded."""

    def __init__(self, policy, key, need):
        self.bands, self.name = policy.bands, f"tree:{policy.name}"
        self._key, self._need = (policy, key), need

    def reserve_need(self, wx, wz):
        return self._need(int(wx), int(wz))

    def __eq__(self, other):
        return isinstance(other, _TreeNeed) and self._key == other._key

    def __hash__(self):
        return hash(self._key)


def _qft_own(w: int, mult: int, acc: Counter) -> None:
    """The gates of `PolicyQFT(w)` that are not phase products, by its own call graph: H at width 1 and `left // 2`
    TwoBitSwap at every split."""
    todo = Counter({int(w): mult})
    while todo:
        v = max(todo)
        m = todo.pop(v)
        if v == 1:
            acc["h"] += m
        if v < 2:
            continue
        left, right = v // 2, v - v // 2
        acc["swap"] += m * (left // 2)
        todo[left] += m
        todo[right] += m


class TreeRun:
    """The full board's recursion under `tree_at(wx, wz)`, the tree the phase-product call on (wx, wz) starts from:
    its cost, reserve need and live peak per call, and the run's census. `policy` is the tcost policy of the bands;
    `key` identifies `tree_at` (same key, same function). `_price_full` and the PhaseProduct provider
    (`pp_provider.TreeProvider`) both read the run from here, so the two cannot disagree."""

    def __init__(self, policy, tree_at, key, narrow: bool = True, spec=None, scan: bool = False):
        """`spec` is the cost convention (default the board's, `fullalg.HEADLINE` with the one-qubit negation); `scan`
        prices the same tree at ForShor's scanned widths (the engine's `forshor_scan_ir` cross-check tier)."""
        f = _full()
        self.f, self.policy, self.key, self.narrow, self.scan = f, policy, key, narrow, scan
        cc, self.fa = f.cc, f.fa
        self.LP = self.fa.to_l2q_full(policy)
        if scan:
            self.LP = self.fa.lpol.with_width_rule(self.LP, "scan")
        self.spec = spec if spec is not None else self.fa.HEADLINE.with_(negate=cc.DEFAULT_NEGATE)
        self.impl = self.spec.negate
        self.tables = [band.table for band in self.LP.bands]
        self._tree_at, self._trees, self._memo = tree_at, {}, {}
        self.holder = _TreeNeed(self.LP, (key, "scan" if scan else "board"),
                                lambda wx, wz: self.need(self.at(wx, wz), wx, wz))

    def at(self, wx, wz):
        if (wx, wz) not in self._trees:                 # kept for the whole run: the memo keys on identity
            self._trees[wx, wz] = self._tree_at(wx, wz)
        return self._trees[wx, wz]

    def _step(self, node, wx, wz):
        _, band, children = node
        tables = self.tables
        if band >= len(tables) or len(children) != 2 * tables[band].k - 1:
            return None
        table = tables[band]
        child = table.next_width(wx, wz)
        return (table, child, children) if child < max(wx, wz) else None

    def _widths(self, table, wx, wz, child, count):
        return narrowing.checkpoint_widths(table, wx, wz, child) if self.narrow else [child] * count

    def _memoized(self, kind, node, wx, wz, rest, fn):
        k = (kind, node if isinstance(node, str) else id(node), wx, wz, *rest)
        if k not in self._memo:
            self._memo[k] = fn()
        return self._memo[k]

    def cost(self, node, wx, wz, controlled):
        """(TCost, leaf calls) of one call on (wx, wz) lowered through `node`."""
        def compute():
            cc, ppp, LP, spec = self.f.cc, self.f.ppp, self.LP, self.spec
            if node == "bands":
                total = (ppp._ctree_cost if controlled else cc.tree_cost)(LP, wx, wz, spec, spec.leaf)
                leaves, a, b = 1, wx, wz
                while (s := LP.step(a, b)) is not None:
                    leaves, a, b = leaves * (2 * s[0].k - 1), s[1], s[1]
                return total, leaves
            s = None if node == "leaf" else self._step(node, wx, wz)
            if s is None:
                return (ppp._cleaf_cost if controlled else cc.leaf_cost)(wx, wz, spec.leaf), 1
            table, child, children = s
            total, leaves = cc.level_cost(cc.census_key(table), child, spec), 0
            for sub, width in zip(children, self._widths(table, wx, wz, child, len(children))):
                c, n = self.cost(sub, width, width, controlled)
                total, leaves = total + c, leaves + n
            return total, leaves
        return self._memoized("cost", node, wx, wz, (controlled,), compute)

    def need(self, node, wx, wz):
        """`Tree.reserveNeed P node wx wz` (ForShor `PhaseProduct/Tree.lean`): (x side, z side)."""
        def compute():
            if node == "bands":
                return self.LP.reserve_need(wx, wz)
            s = None if node == "leaf" else self._step(node, wx, wz)
            if s is None:
                return (0, 0)
            table, child, children = s
            subs = [self.need(sub, width, width)
                    for sub, width in zip(children, self._widths(table, wx, wz, child, len(children)))]
            return (table.immediate_need("x", wx, wz) + table.k * max(x for x, _ in subs),
                    table.immediate_need("z", wx, wz) + table.k * max(z for _, z in subs))
        return self._memoized("need", node, wx, wz, (), compute)

    def peak(self, node, wx, wz):
        """`Tree.peakNeed P node wx wz`: the extra live qubits at the call's peak."""
        def compute():
            ppk = self.f.ppk
            if node == "bands":
                return ppk.peak_reserve(self.LP, wx, wz, self.impl)
            s = None if node == "leaf" else self._step(node, wx, wz)
            if s is None:
                return 0
            table, child, children = s
            return (ppk._sub(table.k * child, wx) + ppk._sub(table.k * child, wz)
                    + max(max(self.peak(sub, width, width)
                              for sub, width in zip(children, self._widths(table, wx, wz, child, len(children)))),
                          ppk.table_scratch(table, child, self.impl)))
        return self._memoized("peak", node, wx, wz, (), compute)

    def callees(self, node, wx, wz, controlled):
        """Counter{bloq: count}: every callee of one call on (wx, wz) lowered through `node`, the bloqs whose costs
        `cost` sums (`cost_conventions.leaf_callees` / `level_callees`, the controlled leaves'), for the gate counts."""
        def compute():
            cc, ppp, LP, spec = self.f.cc, self.f.ppp, self.LP, self.spec
            level_spec = cc.ConventionSpec(name="_", leaf="grid", leaf_options=("grid",), adder=spec.adder,
                                           negsrc=spec.negsrc)
            leaf = ppp.controlled_leaf_callees if controlled else cc.leaf_callees
            out: Counter = Counter()
            if node == "bands":
                nodes, a, b = 1, wx, wz
                while (s := LP.step(a, b)) is not None:
                    for bl, k in cc.level_callees(dict(cc.census_key(s[0])), s[1], level_spec).items():
                        out[bl] += k * nodes
                    nodes, a, b = nodes * (2 * s[0].k - 1), s[1], s[1]
                for bl, k in leaf(a, b, spec.leaf).items():
                    out[bl] += k * nodes
                return out
            st = None if node == "leaf" else self._step(node, wx, wz)
            if st is None:
                out.update(leaf(wx, wz, spec.leaf))
                return out
            table, child, children = st
            out.update(cc.level_callees(dict(cc.census_key(table)), child, level_spec))
            for sub, width in zip(children, self._widths(table, wx, wz, child, len(children))):
                out.update(self.callees(sub, width, width, controlled))
            return out
        return self._memoized("callees", node, wx, wz, (controlled,), compute)

    def site_callees(self, site):
        """Counter{bloq: count} of one plain site, a QFT's own H and TwoBitSwap gates and its twiddles included."""
        from qualtran.bloqs.basic_gates import Hadamard, TwoBitSwap
        name, a, b = site
        if name == "qft":
            own, twiddles, out = Counter(), Counter(), Counter()
            _qft_own(a, 1, own)
            self.fa._qft_twiddles(a, 1, twiddles)
            out[Hadamard()] += own["h"]
            out[TwoBitSwap()] += own["swap"]
            for (_, x, z), m in twiddles.items():
                for bl, k in self.callees(self.at(x, z), x, z, False).items():
                    out[bl] += k * m
            return out
        return Counter(self.callees(self.at(a, b), a, b, name == "cphase_product"))

    def run_cost(self, core):
        """TCost of the run `core` (a `PolicyShorCore`: its own arithmetic and every site of its census, the tree applied
        from its root at every phase-product call)."""
        cc, pr = self.f.cc, self.f.pr
        own = cc.split(self.f.attrs.evolve(core, policy=self.LP, convention=self.spec, raw_sites=()))
        total = own
        for sub, m in pr.expand_sites(self.holder, core.raw_sites, core.balanced_doc, core.widths):
            total = total + self.site_cost(sub).scale(m)
        return total

    def gate_counts(self, core):
        """`fullalg._gate_counts` of the run `core`: the core's own arithmetic counted by the engine on the core without
        its sites, plus every site's callees counted one bloq at a time (Qualtran `QECGatesCost`, tcost `CNOTCount`)."""
        from qualtran.resource_counting import QECGatesCost, get_cost_value
        from tcost.counts import CNOTCount
        own = self.fa._gate_counts(self.f.attrs.evolve(core, policy=self.LP, convention=self.spec, raw_sites=()))
        census: Counter = Counter()
        for sub, m in self.f.pr.expand_sites(self.holder, core.raw_sites, core.balanced_doc, core.widths):
            for bl, k in self.site_callees(sub).items():
                census[bl] += k * m
        out = Counter(own)
        for bl, k in census.items():
            g = _bloq_counts(bl)
            for key, v in g.items():
                out[key] += k * v
        return dict(out)

    # ---- per call, the tree chosen at the call's own widths

    def call_cost(self, wx, wz, controlled):
        return self.cost(self.at(wx, wz), wx, wz, controlled)

    def reserve_need(self, wx, wz):
        return self.need(self.at(wx, wz), wx, wz)

    def pp(self, a, b):
        return self.peak(self.at(a, b), a, b)

    def qft_peak(self, n):                             # policy_peak.qft_peak, with the tree's `pp`
        ppk = self.f.ppk
        best, lo, hi = 0, n, n
        for _ in range(n + 1):
            best = max(best, ppk._qft_split_peak(self.pp, lo), ppk._qft_split_peak(self.pp, hi))
            if hi < 2:
                break
            lo, hi = lo // 2, (hi + 1) // 2
        return best

    def site_peak(self, wx, wz):                       # policy_peak.site_peak
        ppk = self.f.ppk
        if wx == wz:
            return self.pp(wx, wz)
        plan = ppk.default_plan(max(wx, wz), min(wx, wz))
        if plan is None:
            return self.pp(wx, wz)
        return ppk._split_peak(self.pp, plan[0], plan[1], max(wx, wz), min(wx, wz))

    def phase_peaks(self, dW, wW, sW):
        """policy_peak.modmul_phase_peaks: the modular multiplication's eight sequential phases."""
        site_peak, qft_peak = self.site_peak, self.qft_peak
        return [2 + site_peak(dW + 1, wW + 1), qft_peak(wW), qft_peak(dW + 1), 2 + site_peak(wW + 1, dW + 2),
                sW + 2 if self.impl == "legacy" else 3, qft_peak(sW), 2 + site_peak(wW + 1, sW + 1),
                2 + site_peak(dW + 2, wW + 1)]

    def qft_workspace_need(self, n):
        """`qftWorkspaceNeedOf (Tree.reserveNeed P t)` (ForShor `QFT/Statement.lean`)."""
        if n < 2:
            return (0, 0)
        left, right = n // 2, n - n // 2
        x, z = self.reserve_need(left + 1, right + 1)
        lx, lz = self.qft_workspace_need(left)
        rx, rz = self.qft_workspace_need(right)
        return (max(1 + x, max(lx, rx)), max(1 + z, max(lz, rz)))

    def qft_cost(self, w):
        """TCost of one `qft(w)`: its own H and TwoBitSwap gates and every twiddle phase product through the tree."""
        cc, fa = self.f.cc, self.fa
        from qualtran.bloqs.basic_gates import Hadamard, TwoBitSwap
        own, twiddles = Counter(), Counter()
        _qft_own(w, 1, own)
        fa._qft_twiddles(w, 1, twiddles)
        total = cc.callees_cost({Hadamard(): own["h"], TwoBitSwap(): own["swap"]})
        for (_, x, z), m in sorted(twiddles.items(), key=lambda kv: (-max(kv[0][1:]), kv[0])):
            total = total + self.call_cost(x, z, False)[0].scale(m)
        return total

    def site_cost(self, site):
        """TCost of one plain site ("qft", w, 0) or ("(c)phase_product", wx, wz)."""
        name, a, b = site
        if name == "qft":
            return self.qft_cost(a)
        if name in ("phase_product", "cphase_product"):
            return self.call_cost(a, b, name == "cphase_product")[0]
        raise ValueError(f"no tree price for site {site!r}")


@lru_cache(maxsize=None)
def _bloq_counts(bloq) -> dict:
    """One bloq's gate counts in `fullalg._gate_counts`'s keys."""
    from qualtran.resource_counting import QECGatesCost, get_cost_value
    from tcost.counts import CNOTCount
    g = get_cost_value(bloq, QECGatesCost())
    rot = g.rotation
    return {"and": int(g.and_bloq), "toffoli": int(g.toffoli), "cswap": int(g.cswap), "t": int(g.t),
            "rotation": int(sum(rot.values()) if isinstance(rot, dict) else rot), "clifford": int(g.clifford),
            "measurement": int(g.measurement), "cnot": int(get_cost_value(bloq, CNOTCount()))}


def _price_full(policy, tree_at, key, deltas, narrow: bool = True, run=None, sliced: bool = False) -> dict:
    """The full board with `tree_at(wx, wz)` the tree the phase-product call on (wx, wz) starts from. `policy` is the
    tcost policy of the bands; `key` identifies `tree_at` (same key, same function)."""
    run = run or TreeRun(policy, tree_at, key, narrow)
    f = run.f
    cc, pr, fa = f.cc, f.pr, f.fa
    LP, spec, impl, holder = run.LP, run.spec, run.impl, run.holder

    core = fa.core(N)
    widths = dict(core.widths)

    own_core = f.attrs.evolve(core, policy=LP, convention=spec, raw_sites=())
    own = cc.split(own_core)
    sites = pr.expand_sites(holder, core.raw_sites, core.balanced_doc, core.widths)
    calls, qft_own, qfts = Counter(), Counter(), []
    for (name, a, b), count in sites:
        if name == "qft":
            qfts.append((a, count))
            twiddles = Counter()
            fa._qft_twiddles(a, count, twiddles)
            for (_, x, z), m in twiddles.items():
                calls[x, z, False] += m
            _qft_own(a, count, qft_own)
        else:
            calls[a, b, name == "cphase_product"] += count
    from qualtran.bloqs.basic_gates import Hadamard, TwoBitSwap
    qft_gates = cc.callees_cost({Hadamard(): qft_own["h"], TwoBitSwap(): qft_own["swap"]})

    total, leaf_calls, by_call = own + qft_gates, 0, []
    for (wx, wz, controlled), count in sorted(calls.items(), key=lambda kv: (-max(kv[0][:2]), kv[0])):
        c, n = run.call_cost(wx, wz, controlled)
        # freeing:D3 begin
        if sliced:
            from . import sliced_v2
            c = type(c)(c.base - sliced_v2.tree_census(run).call_saving(wx, wz), c.rot)
        # freeing:D3 end
        total, leaf_calls = total + c.scale(count), leaf_calls + n * count
        by_call.append({"wx": wx, "wz": wz, "controlled": controlled, "count": count,
                        "t_without_rotations": c.base * count, "rotations": c.rot * count})

    layout = pr.layout_qubits(holder, widths)
    reserves = pr.layout_need(holder, widths)

    xW, dW, wW, sW = widths["xW"], widths["yW"], widths["workW"], widths["scratchW"]
    phases = run.phase_peaks(dW, wW, sW)              # policy_peak.modmul_phase_peaks
    peak_extra = max(max(phases) if 0 < xW else 0, run.qft_peak(xW))    # policy_peak.order_finding_peak
    base_registers = xW + (dW + 1) + wW + sW + 1
    qubits_peak = base_registers + peak_extra

    trials = fa.trial_count_2048()
    rows = []
    for delta in deltas:
        per_rotation = f.sc.ts_per_rotation(delta, total.rot) if total.rot else 0.0
        t = total.base + total.rot * per_rotation
        rows.append({"delta": delta, "T": t, "ts_per_rotation": per_rotation, "qubits": layout,
                     "score": layout * t, "qubits_peak": qubits_peak, "score_peak": qubits_peak * t,
                     "end_to_end_T": trials * t})
    return {"model": MODEL_FULL["id"], "rule": RULE, "n": N, "t_without_rotations": total.base, "rotations": total.rot,
            "qubits": layout, "qubits_layout": layout, "qubits_peak": qubits_peak,
            "peak_base_registers": base_registers, "peak_extra": peak_extra, "layout_reserves": reserves,
            "trial_count": trials, "leaf_calls": leaf_calls, "widths": widths, "priced": rows,
            "census": {"own": {"t_without_rotations": own.base, "rotations": own.rot},
                       "qft": {"sites": qfts, "h": qft_own["h"], "two_bit_swap": qft_own["swap"],
                               "t_without_rotations": qft_gates.base, "rotations": qft_gates.rot},
                       "sites": [[list(site), count] for site, count in sites],
                       "phase_products": by_call,
                       "distinct_phase_products": len(by_call),
                       "phase_product_calls": sum(calls.values())}}


def run_of(raw: dict) -> TreeRun:
    """The full board's run of the tree in `raw`, one tree from the root of every phase-product call."""
    _require_board_options(raw)
    tree = parse_tree(raw["tree"])
    # freeing:I1 begin
    # Under the scratch negation the run carries the method's impl, so its peaks (`pp`, `phase_peaks`, `full_peak_extras`: Lean's
    # `Tree.peakNeed` with `negationScratch`) are the method's, and every provider call that names the one-qubit impl is refused
    # (`TreeProvider._impl`). Its costs are never read: the full board is refused (`price_full`).
    scratch = raw["scratch_negation"]
    spec = _full().fa.HEADLINE.with_(negate="legacy") if scratch else None
    key = ("tree", tuple(raw["tree"]), "scratch") if scratch else ("tree", tuple(raw["tree"]))
    if scratch:
        return TreeRun(policy_of(raw), lambda wx, wz: tree, key, spec=spec)
    # freeing:I1 end
    return TreeRun(policy_of(raw), lambda wx, wz: tree, ("tree", tuple(raw["tree"])))


def price_full(raw: dict, deltas) -> dict:
    """Full-board price of the order-finding run for a 2048-bit modulus, every phase product lowered through the tree in
    `raw`."""
    # freeing:I1 begin
    if raw["scratch_negation"]:
        from . import negation_overlay
        negation_overlay._refuse("R:negation-full")
    # freeing:I1 end
    run = run_of(raw)
    return _price_full(run.policy, None, run.key, list(deltas), run=run)


#: The exponent widths a 2048-bit modulus gives the reference layout (`QubitCount.reference_widths_2048`): ForShor's
#: full-board claim (`TreeReferenceBalancedPeakIs`) states one peak extra for both.
EXPONENT_WIDTHS = (4095, 4096)


def _full_peak(raw: dict):
    """`({xW: peak extra}, root pairs)` of one run of the full-board budget: the extras as `full_peak_extras` states them and
    the distinct `(wx, wz)` at which the budget asks the tree's peak recurrence (`TreeRun.pp`), sorted."""
    run = run_of(raw)
    seen, pp = set(), run.pp

    def recording(a, b):
        seen.add((int(a), int(b)))
        return pp(a, b)

    run.pp = recording                      # `site_peak` and `qft_peak` call `self.pp`; nothing else reads the instance attribute
    widths = dict(run.fa.core(N).widths)
    phases = run.phase_peaks(widths["yW"], widths["workW"], widths["scratchW"])
    extras = {xw: max(max(phases), run.qft_peak(xw)) for xw in EXPONENT_WIDTHS}
    return extras, sorted(seen)


def full_peak_extras(raw: dict) -> dict:
    """`{xW: peak extra}` of the balanced order-finding run at each 2048-bit exponent width: the most extra qubits any
    phase needs (`modmul_phase_peaks`, every site split, the tree's `Tree.peakNeed`) or the exponent's inverse QFT, as
    ForShor's `Rec.orderFindingPeakUL (ofTree P t) (Tree.peakNeed P t)` evaluates it."""
    return _full_peak(raw)[0]


def full_peak_roots(raw: dict) -> list:
    """The distinct `(wx, wz)` at which that budget calls the tree's peak recurrence, for both exponent widths, sorted: the
    table `tree_route.lean_modules.full_qubits_source` has the kernel evaluate once each. Untrusted data there (a pair the kernel
    does not need costs time; a pair it needs and lacks falls back to the recurrence), so it need not equal ForShor's calls."""
    return _full_peak(raw)[1]


def explicit_tree_at(policy, depth: int):
    """`tree_at` for the policy's own recursion written out as nodes for `depth` levels and `bands` below: one tree
    per site, built from the site's own widths. `policy` is the l2q policy at the board's width rule."""
    built: dict = {}

    def build(wx, wz, levels):
        k = (wx, wz, levels)
        if k not in built:
            s = policy.step(wx, wz)
            if s is None:
                built[k] = "leaf"
            elif levels == 0:
                built[k] = "bands"
            else:
                table, child = s
                band = next(i for i, b in enumerate(policy.bands) if b.table is table or b.table == table)
                built[k] = ("node", band, [build(child, child, levels - 1)] * (2 * table.k - 1))
        return built[k]

    return lambda wx, wz: build(wx, wz, depth)


def calibrate_full(raw: dict, delta: float = 0.01, depths=None, sliced: bool = False, reference=None) -> dict:
    """This module against the engine's own `price_full` for the bands of `raw` as a policy: the tree `bands`, and the
    same policy as explicit nodes to each depth. `agree` is exact equality of T, rotations and both qubit counts.
    `sliced` (freeing:D3): against an engine that prices every shifted `addScaled` as one adder: `reference` is then that engine's
    `price_full(policy, N, delta, detail=False)` (see `calibrate_pp`)."""
    f = _full()
    policy = policy_of(raw)
    LP = f.fa.to_l2q_full(policy)
    reference = reference if reference is not None else f.fa.price_full(policy, N, delta, detail=False)       # freeing:D3
    want = {"T": reference["T"], "t_without_rotations": reference["T_base"], "rotations": reference["rotations"],
            "qubits": reference["qubits"], "qubits_peak": reference["qubits_peak"]}

    def row(result):
        return {"T": result["priced"][0]["T"], "t_without_rotations": result["t_without_rotations"],
                "rotations": result["rotations"], "qubits": result["qubits"], "qubits_peak": result["qubits_peak"]}

    as_bands = _price_full(policy, lambda wx, wz: "bands", ("tree", (1,)), [delta], sliced=sliced)       # freeing:D3
    if depths is None:
        longest = max(len(LP.ladder(c["wx"], c["wz"])) - 1 for c in as_bands["census"]["phase_products"])
        depths = range(1, longest + 3)
    results = {"engine": want, "bands": row(as_bands), "explicit": [], "sites": as_bands["census"]["sites"]}
    for depth in depths:
        explicit = _price_full(policy, explicit_tree_at(LP, depth), ("explicit", depth), [delta], narrow=False, sliced=sliced)  # freeing:D3
        results["explicit"].append({"levels": depth, **row(explicit)})
    results["agree"] = all({k: r[k] for k in want} == want for r in [results["bands"], *results["explicit"]])
    return results


# ---------------------------------------------------------------- the widths, as the kernel states them

def width_code(raw: dict, n: int = N) -> list:
    """ForShor's `Tree.widthCode` of the tree in `raw` on two `n`-bit operands, in its preorder: `[0, w, w]` a call
    lowered as a leaf, `[1, w, w]` one handed to the thresholds, `[2, band, k, w, w, W, arity]` and the children's codes
    for a node that recurses (common width `W < w`, each child at its own checkpoint width). The generated module
    `TreePolicyWidths` (`tree_route.lean_modules.widths_source`) has the kernel prove this list; the price and the
    panel's tree read the same widths (`panel_tree`, `price_pp`)."""
    policy = policy_of(raw)
    tree = parse_tree(raw["tree"])

    def code(node, w):
        if node == "leaf":
            return [0, w, w]
        if node == "bands":
            return [1, w, w]
        _, band, children = node
        table = policy.bands[band].table if band < len(policy.bands) else None
        if table is None or len(children) != 2 * table.k - 1:
            return [0, w, w]
        common = table.child_width(w, "exact")
        if not common < w:
            return [0, w, w]
        out = [2, band, table.k, w, w, common, len(children)]
        for child, cw in zip(children, narrowing.checkpoint_widths(table, w, w, common)):
            out.extend(code(child, cw))
        return out

    return code(tree, n)


# ---------------------------------------------------------------- the panel's tree, for the site

def panel_tree(raw: dict, n: int = N) -> dict:
    """The tree as the site's policy figure draws it (contract v2, the panel's optional `tree`): every node with its band,
    its table's arity k and digest, the width it is called at, its working width, and its children, each at ITS OWN
    checkpoint width.

    `digest` is the 12-character table digest the panel's `bands` and `tables` carry (`policy_view`), so the site resolves
    a node's table from the same panel. Nothing here assumes siblings share an arity or a width; the figure is drawn from
    this structure node by node. A
    node that cannot recurse at the width it meets (missing band, wrong arity, no shrink) is drawn as the leaf it lowers
    to (`kind: "leaf"`, with `lowersAs` naming why). `bands` is one node naming the width-keyed rule: its expansion is
    the band ladder the panel already carries."""
    policy = policy_of(raw)
    tree = parse_tree(raw["tree"])

    def draw(node, w):
        if node in ("leaf", "bands"):
            return {"kind": node, "width": w}
        _, band, children = node
        table = policy.bands[band].table if band < len(policy.bands) else None
        if table is None:
            return {"kind": "leaf", "width": w, "lowersAs": "missingBand"}
        if len(children) != 2 * table.k - 1:
            return {"kind": "leaf", "width": w, "lowersAs": "wrongArity"}
        common = table.child_width(w, "exact")
        if not common < w:
            return {"kind": "leaf", "width": w, "lowersAs": "noShrink"}
        widths = narrowing.checkpoint_widths(table, w, w, common)
        return {"kind": "node", "band": band, "k": table.k, "digest": table.digest[:12], "width": w, "workWidth": common,
                "children": [draw(child, cw) for child, cw in zip(children, widths)]}

    return {"schema": "forshor.policy-tree/v1", "n": n, "root": draw(tree, n)}


# ---------------------------------------------------------------- the full run's census and cross-check tiers

#: The engine's labels of its cross-check tiers (`fullalg._price`); a tree's tiers are the same structure under the tree.
CROSS_CHECK_LABELS = {
    "lean_grid_leaf": "same structure, Lean's W x W grid leaf (NaiveLeaf.lean:53), Qualtran adders: a cross-check, not the score",
    "literal_lean": "literal Lean tier: merged-CPhase leaf, ForShor's Cuccaro adders (2w - 3 Toffolis): a cross-check, not the score",
    "forshor_scan_ir": "upstream ForShor 10fe620's IR: scanned widths, no balanced split (same leaf and adders): a cross-check, "
                       "not the score"}


def _tier(run, core, delta) -> dict:
    f = run.f
    t = run.run_cost(core)
    tpr = f.sc.ts_per_rotation(delta, t.rot) if t.rot else 0.0
    return {"T": t.base + t.rot * tpr, "T_base": int(t.base), "rotations": int(t.rot), "T_per_rotation": tpr,
            "eps": f.sc.rotation_eps(delta, t.rot) if t.rot else None}


def full_census(raw: dict, delta: float, run: "TreeRun" = None) -> dict:
    """What `fullalg._price` reports about the run beyond its T, for the tree in `raw`: the gate counts of the whole run
    (`gate_counts`, `toffoli` = And + Toffoli + CSWAP, `cnot`, `clifford`) and the three cross-check tiers, each the same
    tree under the tier's convention: Lean's grid leaf, the literal Lean tier, and ForShor's scanned-width IR (its
    unbalanced upstream census, the tree's checkpoint widths under the scan rule)."""
    import attrs
    run = run or run_of(raw)
    fa = run.fa
    core = fa.core(N)
    g = run.gate_counts(core)
    negate = run.impl
    checks = {}
    for key, spec in (("lean_grid_leaf", fa.GRID_LEAF), ("literal_lean", fa.LITERAL_LEAN)):
        tier = TreeRun(run.policy, run._tree_at, run.key, run.narrow, spec=spec.with_(negate=negate))
        checks[key] = {**_tier(tier, core, delta), "label": CROSS_CHECK_LABELS[key]}
    scan = TreeRun(run.policy, run._tree_at, run.key, run.narrow, spec=fa.HEADLINE.with_(negate=negate), scan=True)
    cs = fa.core_scan(N)
    shape = fa.main_shape(attrs.evolve(cs, policy=scan.holder))
    from .tree_view import profile
    lad = profile(scan, scan.at(*shape), *shape)
    checks["forshor_scan_ir"] = {**_tier(scan, cs, delta), "qubits": scan.f.pr.layout_qubits(scan.holder, dict(cs.widths)),
                                 "ladder_str": " -> ".join(f"{x['W']}:{x['k'] or 'leaf'}" for x in lad),
                                 "label": CROSS_CHECK_LABELS["forshor_scan_ir"]}
    return {"gate_counts": g, "toffoli": g["and"] + g["toffoli"] + g["cswap"], "cnot": g["cnot"],
            "clifford": g["clifford"], "cross_checks": checks, "lean_grid_leaf_T": checks["lean_grid_leaf"]["T"],
            "literal_lean_T": checks["literal_lean"]["T"]}

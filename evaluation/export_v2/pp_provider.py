"""The PhaseProduct census provider: the one seam between the phase product and the overlays that price a run on it.

ForShor's `PhaseProductLowerer` (`Implementation/Lowerer/Statement.lean`, with the facts in `Lowerer/Facts.lean`) is the
interface every consumer of a phase product reads: a reserve function, the lowered circuits, their footprint and their
live peak. A band policy (`ofPolicy`) and a tree (`ofTree`) are two implementations of it. This module is the same seam
on the pricing side. A provider answers every policy-dependent question an overlay asks:

  coherent(delta)                     the detailed coherent result (`fullalg.price_full(..., detail=True)`'s shape)
  reserve_need(a, b)                  Policy.reserveNeed / Tree.reserveNeed at the call's widths
  qft_workspace_need(n)               qftWorkspaceNeedOf over that reserve function
  peak_reserve(a, b, impl)            the extra live qubits at one product's peak (Rec.peakReserve / Tree.peakNeed)
  site_peak(a, b, impl)               policy_peak.site_peak (the default split of an unbalanced product)
  qft_peak(n, impl)                   policy_peak.qft_peak
  phase_peaks(yW, workW, scratchW, negate)   policy_peak.modmul_phase_peaks, the multiplication's eight phases
  qft_cost(w, spec)                   cost split of one native `qft(w)` (`PolicyQFT`)
  site_cost(site, negate)             cost split of one plain site ("qft", w, 0) / ("(c)phase_product", a, b)
  expand_sites(raw, doc, widths)      the balanced calls' plain sites at the run's reserves
  expand_balanced(site, doc_id)       one balanced call (template, xw, zw, xCap, zCap) split at its capacities
  leaf_census(coherent, step, inst)   a phase-product step's leaves with their exact turns (`leaf_census.Census`)

`BandProvider` is today's code, call for call: every method is the engine function the overlays called on the l2q
policy before this module existed, so a band policy's prices do not move (`pytests/test_pp_provider.py` holds them
equal). `TreeProvider` answers the same questions from the tree's recursion (`tree_overlay.TreeRun`). No overlay knows
which one it holds: there is no rule here, or in any consumer, that is specific to trees.

`of(policy)` is how a consumer gets one: a provider is returned as it is, anything else is a band policy. The third
implementation, `shave_provider.ShavedProvider` (ForShor `ofPolicyShaved`, selector `submittedOverflow := .shave`), is
returned by `of(policy, "shave")`; the overlays hold it as they hold the other two.
"""
from __future__ import annotations

from typing import Any, Dict

from . import engine


#: The selectors whose Lean proofs a tree's lowerer does not carry yet, refused at verification by name
#: (`PhaseProduct.awaiting_proofs`, `intake_v2.refuse_awaiting_proofs`). Empty: the HRS-PP-hybrid's and the approximate-QFT
#: driver's theorems are stated for any `PhaseProductLowerer` (a band policy is `ofPolicy P`, a tree `ofTree P t`), and a
#: tree that selects either is verified and published through the same path as a band policy
#: (`tree_route/tests/test_tree_publication.py`). Naming a selector here refuses a tree that selects it again.
TREE_SELECTORS_AWAITING_PROOFS = ()


def _fa():
    return engine.load().fullalg


class PhaseProduct:
    """The interface. Concrete providers are hashable (the overlays memoize per provider)."""

    route = "?"
    #: The selectors (`TREE_SELECTORS_AWAITING_PROOFS`'s names) whose Lean proofs this provider's lowerer still lacks.
    awaiting_proofs: tuple = ()

    def to_json(self) -> Dict[str, Any]:
        raise NotImplementedError

    def export_view(self, printed: Dict[str, Any]) -> Dict[str, Any]:
        """`printed` as the export the readout route's gates rule on: the document itself for a band policy."""
        return printed

    def panel(self, view: Dict[str, Any], *, board: str, **panel_args) -> Dict[str, Any]:
        """The panel of one board's view (`mapping.panel_of`)."""
        from . import mapping
        return mapping.panel_of(view, board=board, **panel_args)

    def readout_evidence(self, document: Dict[str, Any], verifier_pin: str, lean_source: bytes) -> Dict[str, Any]:
        """The measured readout's evidence for a submission whose document is not a policy export: the rule, the pin,
        the document's digest, the priced bands and the source (`readout_overlay.bind_compiled_readout`'s fields, from the
        document as it is given, for a provider that has no reference IR to re-check)."""
        from hashlib import sha256
        from . import readout_overlay
        from .canon import policy_digest, sha256_hex
        if verifier_pin != readout_overlay.VERIFIER_PIN:
            raise ValueError("readout requires the pinned verifier build")
        return {"mode": "semiclassical", "pricingRule": readout_overlay.RULE, "ruleSha256": readout_overlay.rule_fingerprint(),
                "verifierPin": verifier_pin, "irSha256": sha256_hex(document),
                "policyDigest": policy_digest(self.policy.to_json()), "sourceSha256": sha256(lean_source).hexdigest()}


class BandProvider(PhaseProduct):
    """A band policy: the engine's own functions on `fullalg.to_l2q_full(policy, "exact")`."""

    route = "policy"

    def __init__(self, policy):
        fa = _fa()
        self.policy = policy
        self.lp = policy if isinstance(policy, fa.lpol.PhasePolicy) else fa.to_l2q_full(policy, "exact")

    def __eq__(self, other):
        return isinstance(other, BandProvider) and self.lp == other.lp

    def __hash__(self):
        return hash(("band", self.lp))

    def to_json(self):
        return self.policy.to_json()

    def coherent(self, delta):
        return _fa().price_full(self.policy, 2048, delta, detail=True)

    def reserve_need(self, a, b):
        return self.lp.reserve_need(int(a), int(b))

    def qft_workspace_need(self, n):
        return tuple(_fa().pi.qft_workspace_need(self.lp, int(n)))

    def peak_reserve(self, a, b, impl):
        return _fa().ppk.peak_reserve(self.lp, a, b, impl)

    def site_peak(self, a, b, impl):
        return _fa().ppk.site_peak(self.lp, a, b, impl)

    def qft_peak(self, n, impl):
        return _fa().ppk.qft_peak(self.lp, n, impl)

    def phase_peaks(self, yW, workW, scratchW, negate):
        return _fa().ppk.modmul_phase_peaks(self.lp, yW, workW, scratchW, negate)

    def qft_cost(self, w, spec):
        fa = _fa()
        return fa.cc.split(fa.pr.PolicyQFT(self.lp, w, spec))

    def site_cost(self, site, negate):
        fa = _fa()
        return fa.cc.split(fa.pr.site_bloq(self.lp, site, fa.HEADLINE.with_(negate=negate)))

    def expand_sites(self, raw_sites, doc, widths):
        return _fa().pr.expand_sites(self.lp, raw_sites, doc, widths)

    def expand_balanced(self, site, doc_id):
        return _fa().pr._expand_balanced(self.lp, site, doc_id)

    def leaf_census(self, coherent, step, inst):
        from . import leaf_census
        return leaf_census.band_leaf_census(self.policy, coherent, step, inst)


class TreeProvider(PhaseProduct):
    """A tree submission: every answer from the tree's recursion (`tree_overlay.TreeRun`), one tree from the root of
    every phase-product call, the board's exact widths and one-qubit negation."""

    route = "tree"
    awaiting_proofs = TREE_SELECTORS_AWAITING_PROOFS

    def __init__(self, raw: dict, proofs=None):
        from . import tree_overlay
        self.raw = raw
        #: The record's kernel proofs the panel names (`widths`, `fullQubits`), set by the publisher from the checked record.
        self.proofs = proofs
        self.run = tree_overlay.run_of(raw)
        self.policy = self.run.policy
        from .canon import policy_digest
        self._key = ("tree", tuple(raw["tree"]), policy_digest(self.policy.to_json()))
        # freeing:I1 begin
        if raw["scratch_negation"]:                  # a scratch-negation tree is never the one-qubit tree's cache key
            self._key += ("scratch",)
        # freeing:I1 end
        self._coherent: Dict[float, dict] = {}

    def __eq__(self, other):
        return isinstance(other, TreeProvider) and self._key == other._key

    def __hash__(self):
        return hash(self._key)

    def to_json(self):
        """The identity a cache keys on: the bands (a policy's own `mode` and `bands`) and the tree."""
        doc = self.policy.to_json()
        return {"mode": f"tree:{doc['mode']}", "bands": {"bands": doc["bands"], "tree": list(self.raw["tree"])}}

    def export_view(self, printed):
        """A printed tree document as the policy export the readout route's gates read: the same keys, under the schema
        its readout selects (a tree prints no reference IR; the gates read the selection keys)."""
        from .readout_overlay import MEASURED_SCHEMA
        readout = printed.get("submitted_readout", "coherent")
        schema = MEASURED_SCHEMA if readout == "semiclassical" else "forshor.policy-submission/v1"
        return {**printed, "schema": schema, "submitted_readout": readout}

    def panel(self, view, *, board, **panel_args):
        """The panel of `view`: the band policy's own (`mapping.panel_of`), with the tree the site draws, the kernel proof of
        the widths and, on the full board, the kernel proof of its Q when the price is the plain reference circuit that proof
        covers (`tree_view.tree_panel`)."""
        from . import tree_view
        full = None
        if self.proofs is not None and board == "full":
            q = self.proofs["fullQubits"]
            full = {"theorem": q["theorem"], "moduleSha256": q["sha256"], "extra": q["extra"]}
        panel = tree_view.tree_panel(view, self.raw, board=board, full_qubits_proof=full, **panel_args)
        if self.proofs is not None:
            tree = panel["tree"]
            proved = tree.pop("fullQubitsProof", None)
            tree["widthsProof"] = {"theorem": self.proofs["widths"]["theorem"], "moduleSha256": self.proofs["widths"]["sha256"]}
            if proved is not None:
                tree["fullQubitsProof"] = proved
        return panel

    def _impl(self, impl):
        if impl != self.run.impl:
            raise ValueError(f"a tree is priced with the board's negation {self.run.impl!r}, not {impl!r}")

    def reserve_need(self, a, b):
        return tuple(self.run.reserve_need(int(a), int(b)))

    def qft_workspace_need(self, n):
        return self.run.qft_workspace_need(int(n))

    def peak_reserve(self, a, b, impl):
        self._impl(impl)
        return self.run.pp(int(a), int(b))

    def site_peak(self, a, b, impl):
        self._impl(impl)
        return self.run.site_peak(int(a), int(b))

    def qft_peak(self, n, impl):
        self._impl(impl)
        return self.run.qft_peak(int(n))

    def phase_peaks(self, yW, workW, scratchW, negate):
        self._impl(negate)
        return self.run.phase_peaks(int(yW), int(workW), int(scratchW))

    def qft_cost(self, w, spec):
        self._impl(spec.negate)
        return self.run.qft_cost(int(w))

    def site_cost(self, site, negate):
        self._impl(negate)
        name, a, b = site
        return self.run.site_cost((name, int(a), int(b)))

    def expand_sites(self, raw_sites, doc, widths):
        return _fa().pr.expand_sites(self.run.holder, raw_sites, doc, widths)

    def expand_balanced(self, site, doc_id):
        return _fa().pr._expand_balanced(self.run.holder, site, doc_id)

    def coherent(self, delta):
        """The detailed coherent result in `fullalg.price_full(..., detail=True)`'s shape: the run's T, its census by
        part (each template call, as `fullalg.parts` lists them, and the template's own arithmetic), the qubit counts
        and the widths. The keys the overlays read are the engine's; `ladder` is the band chain the engine reports and
        a tree has none, so it is null."""
        delta = float(delta)
        if delta not in self._coherent:
            self._coherent[delta] = _tree_coherent(self, delta)
        return self._coherent[delta]

    def leaf_census(self, coherent, step, inst):
        from . import leaf_census
        return leaf_census.tree_leaf_census(self, coherent, step, inst)

    def standalone_schedule(self, eng, n):
        """`primitive_overlay._schedule`'s layout of one root, over the tree's calls: each recursing call's own level
        (the engine's call graph at the call's width and its common child width), each leaf's four Ands per product
        cell, one phase site on each operand bit of every leaf, and the live-slot peak along every distinct root-to-leaf
        path (`paths`), which the overlay's bound takes the deepest of. A tree that defers to the bands at its root is
        the band policy's schedule exactly (`pytests/test_primitive_overlay.py`)."""
        from . import tree_view
        tb, currency = eng.tcost.bloqs, eng.tcost.currency
        from qualtran.resource_counting import QECGatesCost, get_cost_value
        policy, calls = tree_view.walk(self.raw, n)
        sides = tb.arity(policy.mode)
        table_t = table_meas = leaf_t = leaf_meas = sites = leaves = 0
        stack, paths = [], set()
        for call in calls:
            depth = call[1]
            del stack[depth:]
            above = stack[-1] if stack else (0, 0)             # (parent extra, table peak) of the call's parent
            if call[0] == "node":
                _, _, w, _, table, child, _ = call
                for bloq, mult in tb._level_call_graph(policy.mode, table, w, child, ()).items():
                    g = get_cost_value(bloq, QECGatesCost())
                    if g.rotation:
                        raise ValueError("standalone arithmetic must not contain an uncharged rotation")
                    table_t += mult * int(g.t + currency.TS_PER_TOFFOLI * (g.toffoli + g.and_bloq + g.cswap))
                    table_meas += mult * int(g.measurement)
                extra = above[0] + sides * (table.k * child - w)
                ops = {op[0] for op in table.ops}
                stack.append((extra, max(above[1], extra + max(child - 1 if "addScaled" in ops else 0,
                                                              int("negate" in ops)))))
            else:
                w = call[2]
                products, cells = (2 * w, w * w) if sides == 2 else (5 * w, 3 * w * w)
                leaves += 1
                sites += 2 * w if sides == 2 else 3 * w - 2
                leaf_t += currency.TS_PER_TOFFOLI * 4 * cells
                leaf_meas += 4 * cells
                paths.add((above[1], above[0], products, products + 2 * (sides - 1) * w + 1))
        deepest = max(c[1] for c in calls)
        width = max(c[2] for c in calls if c[1] == deepest)
        return {"sides": sides, "leafCalls": leaves, "leafWidth": width, "sites": sites,
                "arithmeticT": table_t + leaf_t, "arithmeticMeasurements": table_meas + leaf_meas,
                "liveBase": sides * n,
                "paths": [dict(zip(("tablePeak", "parentExtra", "leafProducts", "leafHold"), p)) for p in sorted(paths)]}


def of(policy, overflow=None) -> PhaseProduct:
    """The provider of `policy`: a provider as it is, a band policy (tcost or l2q) as `BandProvider`. `overflow` is the
    policy's overflow selector (`submittedOverflow`): None or "grow" (the default, omission) changes nothing; "shave"
    lowers the band policy ancilla-free (`shave_provider.ShavedProvider`, ForShor `ofPolicyShaved`)."""
    if overflow == "shave":
        from . import shave_provider
        return shave_provider.of(policy, overflow)
    if overflow not in (None, "grow"):
        raise ValueError(f"unknown overflow mode {overflow!r}")
    return policy if isinstance(policy, PhaseProduct) else BandProvider(policy)


# ---------------------------------------------------------------------------------------------- the tree's run


def _tree_coherent(pp: TreeProvider, delta: float) -> dict:
    import json
    from . import tree_overlay

    run = pp.run
    f, fa = run.f, run.fa
    cc = f.cc
    priced = tree_overlay._price_full(run.policy, None, run.key, [delta], run=run)
    row = priced["priced"][0]
    tpr = row["ts_per_rotation"]
    total = cc.TCost(priced["t_without_rotations"], priced["rotations"])
    core = fa.core(tree_overlay.N)
    widths = dict(core.widths)
    parts, site_sum = [], cc.ZERO
    for site, k in core.raw_sites:
        name, a = site[0], site[1]
        b = site[2] if name != "qft" else 0
        subs = pp.expand_sites(((site, 1),), core.balanced_doc, core.widths)
        sc_ = cc.ZERO
        for sub, m in subs:
            sc_ = sc_ + run.site_cost(sub).scale(m)
        sc_ = sc_.scale(k)
        site_sum = site_sum + sc_
        Rx, Rz = run.qft_workspace_need(a) if name == "qft" else run.reserve_need(a, b)
        parts.append({"part": fa._site_label((name, a, b), widths), "site": name, "xw": a, "zw": b, "count": k,
                      "T": sc_.base + sc_.rot * tpr, "rotations": sc_.rot, "lean_static_qubits": a + b + Rx + Rz,
                      "reserve": [Rx, Rz],
                      "balanced_into": ([{"site": s_[0], "xw": s_[1], "zw": s_[2], "count": m} for s_, m in subs]
                                        if name.startswith("balanced_") else None),
                      "ladder": None})
    own = cc.TCost(total.base - site_sum.base, total.rot - site_sum.rot)
    census_own = priced["census"]["own"]
    if (own.base, own.rot) != (census_own["t_without_rotations"], census_own["rotations"]):
        raise AssertionError("the tree's parts do not add up to its run: the template's own arithmetic is "
                             f"{(own.base, own.rot)} by difference and {census_own} by its census")
    parts.append({"part": "the template's own arithmetic (Step 3 and Step 4 adders, negates; Clifford gates)",
                  "site": "own", "xw": None, "zw": None, "count": 1, "T": own.base + own.rot * tpr,
                  "rotations": own.rot, "lean_static_qubits": None, "reserve": None, "balanced_into": None,
                  "ladder": None})
    T = row["T"]
    for r in parts:
        r["share"] = r["T"] / T if T else 0.0
    out = {"n": tree_overlay.N, "delta": delta, "model": tree_overlay.MODEL_FULL["id"], "width_rule": "exact",
           "negate": run.impl, "T": T, "T_base": priced["t_without_rotations"], "rotations": priced["rotations"],
           "T_per_rotation": tpr, "eps": f.sc.rotation_eps(delta, priced["rotations"]),
           "qubits": priced["qubits"], "qubits_layout": priced["qubits_layout"], "qubits_peak": priced["qubits_peak"],
           "peak_base_registers": priced["peak_base_registers"], "peak_extra": priced["peak_extra"],
           "widths": widths, "parts": parts, "trial_count": priced["trial_count"],
           "end_to_end": priced["trial_count"] * T, "route": "tree"}
    return json.loads(json.dumps(out))

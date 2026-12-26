"""The bit-sliced adder option (`sliced_add_overlay`): every shifted `addScaled` is ONE adder of width `w2 - sh`.

What this file holds the overlay to, and against what:

* THE RULE, per op (fast): the saving of one shifted add is the engine's own price of what it charges now less the engine's own
  price of the one adder (`Add`/`Subtract(QInt(w2 - sh))`; one CNOT at width 1; nothing at width <= 0), on each of the two cost
  paths (the full run: no shift charge; the board: plus `ShiftL` and `ShiftR`). The sliced realisation computes
  `(dst +- (src << sh)) mod 2^w` (exhaustive, bounded sizes).
* THE ORACLE (slow): the reference implementation of the same rule as an ENGINE change (the `ShiftedAdd` patch to
  `evaluation/engine`), applied here at RUN TIME to the loaded engine by monkeypatching (nothing on disk changes), prices the
  policy with the ordinary pipeline. The overlay on the UNMODIFIED engine must reproduce that run: the full run (T, T_base, the
  gate counts, every part, every root, the grid-leaf and scanned-width tiers), the single-product board, and every overlay that
  re-derives a QFT or a phase-product site (readout, QFT design, composed) through `SlicedProvider`.
* DEFAULTS: `sliced=None` adds no key and no argument anywhere; the existing byte-identical golden tests cover the prices.
* REFUSALS: every combination the option does not compose with is refused by name (`R:sliced-...`), before anything is priced.
"""
import contextlib
import functools
import gc
import hashlib
import inspect
import json
import re
import sys
from itertools import product
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from export_v2 import canon, engine, epoch, mapping, pp_provider, pricing, sliced_add_overlay as sao  # noqa: E402

DATA = Path(__file__).parent / "data"
POLICY = DATA / "real/1bc92ac6e1e82ba3.policy.json"
DECL = {"declaration": "slicedAdd", "sourceSha256": "ab" * 32}
LIVE_EPOCH = "ab1f8887b1b50e56"
DESIGN = {"data": {"backend": "catalytic", "target": "approximate", "max_error": "25e-5"}}


@pytest.fixture(scope="module")
def eng():
    return engine.load()


@pytest.fixture(scope="module")
def policy_json():
    return json.loads(POLICY.read_text())


@pytest.fixture(scope="module")
def policy(eng, policy_json):
    return eng.tables.Policy.from_json(policy_json).with_widths("exact")


def compiled_design():
    """The compiled QFT design this file prices (an explicit reference-topology one that moves the price)."""
    from export_v2 import full_run_design
    doc = {"schema": "forshor.policy-submission-semiclassical/v1", "submitted_readout": "semiclassical",
           "submitted_full_run": {"schema": "forshor.full-run-selection/v1",
                                  "design": {"schema": "forshor.design-local/v1", "modmul": "reference", "qft": DESIGN}}}
    return full_run_design.design_of(full_run_design.selection_of(doc))


# =============================================================================================== the epoch and the defaults
def test_the_epoch_is_the_live_one():
    """The pre-push probe: nothing under `evaluation/engine/` or `evaluation/estimator/` changed."""
    assert canon.epoch_of(epoch.model_of()) == LIVE_EPOCH == sao.EPOCH


def test_an_omitted_option_is_the_default_call_and_names_nothing_new():
    for fn in (pricing.price_views, pricing.full_hooks):
        assert inspect.signature(fn).parameters["sliced"].default is None
    assert sao.rule_fingerprint() == hashlib.sha256(Path(sao.__file__).read_bytes()).hexdigest()


def test_the_declaration_has_one_shape():
    assert sao.declared(DECL) == ("slicedAdd", "ab" * 32)
    for bad in (None, "slicedAdd", {}, {"declaration": "x"}, {"declaration": "", "sourceSha256": "y"},
                {**DECL, "extra": "z"}, {"declaration": 1, "sourceSha256": "y"}):
        with pytest.raises(ValueError, match="bit-sliced adder is declared as"):
            sao.declared(bad)


# =============================================================================================== refusals by name
REFUSAL_CASES = [
    ("R:sliced-hybrid", dict(hybrid=object())),
    ("R:sliced-aqft", dict(aqft={"driver": "x"})),
    ("R:sliced-primitive", dict(primitive={"primitive": "catalyticB2"})),
    ("R:sliced-full-primitive", dict(full_primitive={"primitive": "catalyticB2"})),
    ("R:sliced-synthesis", dict(fallback={"global": "fallback"})),
    ("R:sliced-leaf", dict(leaf=object())),
    ("R:sliced-tree", dict(tree=True)),
    ("R:sliced-ptp", dict(boards=["pp", "ptp"])),
]


@pytest.mark.parametrize("name,kwargs", REFUSAL_CASES, ids=[c[0] for c in REFUSAL_CASES])
def test_every_combination_the_option_does_not_compose_with_is_refused_by_name(name, kwargs):
    assert name in sao.REFUSALS
    with pytest.raises(ValueError) as e:
        sao.check_request(DECL, **kwargs)
    assert str(e.value).startswith(name + ": ")


def test_a_design_with_catalytic_phase_steps_is_refused_by_name(monkeypatch):
    from export_v2 import phase_overlay
    monkeypatch.setattr(phase_overlay, "parse_phase", lambda design: {"step2": object()})
    with pytest.raises(ValueError, match=r"^R:sliced-phase-step: "):
        sao.check_request(DECL, design={"anything": 1})
    sao.check_request(DECL, design=None)                  # no design: nothing to refuse


def test_the_refusals_stop_the_request_before_anything_is_priced(policy, monkeypatch):
    """`price_views` refuses first: the full-run pricer is never reached."""
    boom = SimpleNamespace(readout="coherent")

    def pricer(*a, **k):
        raise AssertionError("priced a refused request")

    # freeing:D1, D2, D4, D5 -- the hybrid, the driver, catalyticB2 and the PhaseTripleProduct board are priced by `sliced_v2`
    # (`test_sliced_v2.py`); a primitive that is not catalyticB2 keeps its refusal by name
    for name, kwargs in (("R:sliced-primitive", dict(primitive={"p": 1})),
                         ("R:sliced-full-primitive", dict(full_primitive={"p": 1})),
                         ("R:sliced-synthesis", dict(fallback={"global": "x"})),
                         ("R:sliced-leaf", dict(leaf=object()))):
        with pytest.raises(ValueError, match="^" + re.escape(name)):
            pricing.price_views(policy, "t", "1e-2", ["pp", "full"], sliced=DECL, pricer=pricer, **kwargs)

    class Tree(pp_provider.PhaseProduct):
        route = "tree"

    # freeing:D3 -- a tree is priced (`test_sliced_v2.py`); beside anything but the coherent run, the readout and the design it is refused
    with pytest.raises(ValueError, match="^R:sliced-hybrid"):
        pricing.price_views(Tree(), "t", "1e-2", ["full"], sliced=DECL, pricer=pricer, hybrid=boom)
    with pytest.raises(ValueError, match="^R:sliced-aqft"):
        pricing.full_hooks(Tree(), {}, {}, "1e-2", aqft={"d": 1}, sliced=DECL)
    with pytest.raises(ValueError, match="^R:sliced-synthesis"):
        pricing.full_hooks(policy, {}, {}, "1e-2", fallback={"global": "x"}, sliced=DECL)


def test_mapping_refuses_the_blocks_the_option_does_not_compose_with():
    base = {"T": 1.0, "slicedAdd": {}}
    assert [k for k, _ in mapping.SLICED_REFUSED_BLOCKS] == ["expected", "synthesis", "kick"]      # freeing:D1, D2, D5, H3; leaf priced
    for key, name in mapping.SLICED_REFUSED_BLOCKS:
        with pytest.raises(ValueError, match="^" + re.escape(name)):
            mapping.ranked_price_of({**base, key: {}})
    # without the option the same blocks are not touched by this check
    mapping.check_sliced_blocks({"T": 1.0, "hybrid": {}})
    # the ranked price of a sliced reference run is the run's own (the annotation is evidence, not a price)
    assert mapping.ranked_price_of(base) is base
    # freeing:D4 -- a PhaseTripleProduct panel is built; only its Lean-evaluated Q label is refused
    with pytest.raises(ValueError, match="^R:sliced-lean-peak"):
        mapping.panel_of({"qubits_label": "", "qubits_rule": "", "slicedAdd": {}}, epoch="e", row_id="r", board="ptp", delta="1e-2",
                         verification={}, lean_peak=True)
    # freeing:D5 -- a primitive block that is neither catalyticB2 nor adaptiveB3 is refused beside the option
    with pytest.raises(ValueError, match="^R:sliced-primitive"):
        mapping.panel_of({"qubits_label": "", "qubits_rule": "", "slicedAdd": {}, "primitive": {"backend": "kitaev"}}, epoch="e",
                         row_id="r", board="pp", delta="1e-2", verification={})
    with pytest.raises(ValueError, match="^R:sliced-lean-peak"):
        mapping.full_run_of({"full": {"slicedAdd": {}}}, lean_peak=True)


# =============================================================================================== the rule, op by op
def _price(eng, bloq):
    return dict(sao._cost(bloq, "full"))


@pytest.mark.parametrize("w2,sh,neg", [(8, 1, False), (8, 3, True), (6, 4, False), (6, 5, True), (9, 8, False), (9, 8, True),
                                       (5, 4, False)])
def test_the_saving_of_one_op_is_the_engine_price_of_the_wide_adder_less_the_narrow_one(eng, w2, sh, neg):
    from qualtran import QInt
    from qualtran.bloqs.arithmetic import Add, Subtract
    wide = (Subtract if neg else Add)(QInt(w2))
    m = w2 - sh
    got = dict(sao.op_saving("full", w2, sh, neg))
    if m >= 2:
        narrow = (Subtract if neg else Add)(QInt(m))
        want = {k: _price(eng, wide)[k] - _price(eng, narrow)[k] for k in got}
        # Qualtran's Gidney adder: 4 (w - 1) T, so a shift of `sh` saves 4 sh T
        assert got["T"] == 4 * sh
    else:
        want = _price(eng, wide)               # width 1: one CNOT (a Clifford) replaces the adder
        want = {k: want[k] - (1 if k in ("clifford", "cnot") else 0) for k in got}
    assert got == want


def test_a_shift_out_of_the_register_removes_the_whole_adder_and_a_shift_to_width_one_leaves_one_cnot(eng):
    from qualtran import QInt
    from qualtran.bloqs.arithmetic import Add, Subtract
    for w2, sh in ((5, 5), (5, 7), (5, 9)):                       # sh >= w2: the source is shifted out
        for neg in (False, True):
            got = dict(sao.op_saving("full", w2, sh, neg))
            assert got == _price(eng, (Subtract if neg else Add)(QInt(w2)))
            assert sao._leaf("full", w2 - sh, neg) is None
    got = dict(sao.op_saving("full", 6, 5, False))                # w2 - sh == 1: one CNOT
    assert got["T"] == 4 * 5 and got["cnot"] == _price(eng, Add(QInt(6)))["cnot"] - 1


@pytest.mark.parametrize("w2,sh,neg", [(8, 3, False), (8, 3, True), (7, 1, False)])
def test_the_board_path_also_drops_the_shift_cnots(eng, w2, sh, neg):
    """The board charges `ShiftL` and `ShiftR` (`sh` CNOTs each) around the full-width add; the option removes them as well."""
    full, board = dict(sao.op_saving("full", w2, sh, neg)), dict(sao.op_saving("board", w2, sh, neg))
    assert board["T"] == full["T"] == 4 * sh                      # shifts are Clifford: the same T
    assert board["cnot"] == full["cnot"] + 2 * sh
    assert board["clifford"] == full["clifford"] + 2 * sh


def sliced_add(dst, src, w, sh, neg):
    """The option's realisation as bits: the low `w - sh` bits of `src` added into (or subtracted from) the high `w - sh` bits of
    `dst`, modulo 2^(w - sh); nothing when `w - sh <= 0`."""
    m = w - sh
    if m <= 0:
        return dst
    lo, hi = src & ((1 << m) - 1), dst >> sh
    hi = (hi + (-lo if neg else lo)) % (1 << m)
    return (hi << sh) | (dst & ((1 << sh) - 1))


def test_the_sliced_add_computes_dst_plus_or_minus_src_shifted_modulo_2_to_the_w():
    """Exhaustive over every register pair and every shift at the widths 1..6, both signs: it IS `addScaled`."""
    for w in range(1, 7):
        for sh in range(0, w + 3):
            for neg in (False, True):
                for dst, src in product(range(1 << w), repeat=2):
                    want = (dst + (-1 if neg else 1) * (src << sh)) % (1 << w)
                    assert sliced_add(dst, src, w, sh, neg) == want, (w, sh, neg, dst, src)


def test_the_sliced_add_agrees_with_qualtrans_own_adder_on_the_slices():
    """The narrow adder the rule prices IS Qualtran's `Add` on the slices (its classical action): the slice's sum is the
    sliced add's high bits. (A negated source is priced as the `Subtract` of the same width; the sign convention of that
    bloq's two registers is the engine's, so only the unsigned sum is compared here.)"""
    from qualtran import QInt
    from qualtran.bloqs.arithmetic import Add
    w, sh = 6, 2
    m = w - sh
    adder = Add(QInt(m))
    to_signed = lambda v: v - (1 << m) if v >= 1 << (m - 1) else v
    for dst, src in product(range(1 << w), range(1 << w)):
        lo, hi = src & ((1 << m) - 1), dst >> sh
        out = adder.on_classical_vals(a=to_signed(lo), b=to_signed(hi))
        assert sliced_add(dst, src, w, sh, False) == ((out["b"] % (1 << m)) << sh) | (dst & ((1 << sh) - 1))


# =============================================================================================== the levels
def test_the_levels_are_the_engines_and_carry_the_shifted_ops(eng, policy):
    pp = pp_provider.of(policy)
    cen = sao.census_of(pp.lp)
    levels = cen.levels(2048, 2048)
    assert [lv.level for lv in levels] == list(range(len(levels))) and levels[0].nodes == 1
    nodes, wx = 1, 2048
    for lv in levels:
        T, w2 = pp.lp.step(wx, wx)
        assert lv.width == w2 and lv.nodes == nodes and lv.sides == 2
        census = T.census()
        assert sum(lv.ops.values()) <= census["addScaled"]
        nodes *= census["phaseProduct"]
        wx = w2
    assert sum(sum(lv.ops.values()) for lv in levels) > 0       # the fixture policy has shifted adds
    board = sao.board_levels(policy, 2048)
    assert [(b.width, b.nodes, b.ops) for b in board] == [(f.width, f.nodes, f.ops) for f in levels]


def test_a_qft_saves_its_twiddles_phase_products(eng, policy):
    cen = sao.census_of(pp_provider.of(policy).lp)
    twiddles = sao.Counter()
    sao._qft_twiddles(100, 1, twiddles)
    want = sao._zero()
    for (nm, a, b), m in twiddles.items():
        sao._add(want, cen.site(nm, a, b), m)
    assert cen.site("qft", 100, 0) == want and cen.site("qft", 1, 0) == sao._zero()
    assert cen.site("phase_product", 300, 300) == cen.site("cphase_product", 300, 300)


# =============================================================================================== the oracle: the engine change
SHIFT_KEY = re.compile(r"^addScaled_(neg|pos)_b(\d+)$")


def _clear_caches():
    for o in gc.get_objects():
        if isinstance(o, functools._lru_cache_wrapper):
            o.cache_clear()


@contextlib.contextmanager
def engine_with_sliced_adders(eng):
    """The REFERENCE implementation: the engine change (`ShiftedAdd`; `l2q_full.cost_conventions.level_callees` and
    `tcost.bloqs._level_call_graph`), applied to the loaded engine at run time and undone on exit. Nothing on disk changes.
    The Cuccaro tier (`literal_lean`) is left at Lean's full-width charge, as the overlay leaves it."""
    from qualtran import QInt
    from qualtran.bloqs.arithmetic import Add, Subtract
    from qualtran.bloqs.basic_gates import CNOT
    from tcost import bloqs as tb
    fa = eng.fullalg
    LP, CC = fa.lpol, fa.cc
    orig_census, orig_level, orig_graph = LP.ToomCookTable.census, CC.level_callees, tb._level_call_graph

    def census(self):
        c = orig_census(self)
        for o in self.ops:
            if o["op"] == "addScaled" and o.get("shift", 0):
                k = f"addScaled_{'neg' if o.get('negSrc') else 'pos'}_b{int(o['shift'])}"
                c[k] = c.get(k, 0) + 1
        return c

    def level_callees(cen, w2, spec):
        if spec.adder == "cuccaro":
            return orig_level(cen, w2, spec)
        base = dict(cen)
        shifted = [(k, v) for k, v in base.items() if SHIFT_KEY.match(k)]
        for k, v in shifted:
            del base[k]
            base["addScaled"] -= v
            if SHIFT_KEY.match(k).group(1) == "neg":
                base["addScaled_negSrc"] -= v
        assert spec.negsrc == "subtract"
        out = orig_level(base, w2, spec)
        for k, v in shifted:
            neg, b = SHIFT_KEY.match(k).group(1) == "neg", int(SHIFT_KEY.match(k).group(2))
            m = w2 - b
            if m <= 0:
                continue
            blk = CNOT() if m == 1 else (Subtract if neg else Add)(QInt(m))
            out[blk] = out.get(blk, 0) + 2 * v
        return out

    def level_call_graph(mode, table, w, W2, children):
        import collections
        sides = tb.arity(mode)
        counts = collections.Counter()
        for op in table.ops:
            kind = op[0]
            if kind == "shiftL":
                counts[tb.ShiftL(W2, op[2])] += sides
            elif kind == "shiftR":
                counts[tb.ShiftR(W2, op[2])] += sides
            elif kind == "negate":
                counts[tb.NegateW(W2)] += sides
            elif kind == "addScaled":
                m = W2 - op[4] if op[4] else W2
                if not tb._is_concrete(m):                  # the symbolic walk: one adder of the symbolic width
                    counts[tb.AddNegSrcW(m) if op[3] else Add(QInt(m))] += sides
                elif m >= 1:
                    counts[CNOT() if (m == 1 and op[4]) else (tb.AddNegSrcW(m) if op[3] else Add(QInt(m)))] += sides
        for child in children:
            counts[child] += 1
        L, top = tb._limb_widths(table, w)
        for unc in (False, True):
            counts[tb.Extend(top, W2, True, unc)] += sides
            counts[tb.Extend(L, W2, False, unc)] += sides * (table.k - 1)
        return dict(counts)

    _clear_caches()
    LP.ToomCookTable.census, CC.level_callees, tb._level_call_graph = census, level_callees, level_call_graph
    try:
        yield
    finally:
        LP.ToomCookTable.census, CC.level_callees, tb._level_call_graph = orig_census, orig_level, orig_graph
        _clear_caches()


@pytest.fixture(scope="module")
def legacy_full(eng, policy):
    return eng.fullalg.price_full(policy, 2048, 0.01, detail=True)


@pytest.fixture(scope="module")
def reference_full(eng, policy):
    """The engine change's own full-run price of the policy (the oracle)."""
    with engine_with_sliced_adders(eng):
        return eng.fullalg.price_full(policy, 2048, 0.01, detail=True)


@pytest.fixture(scope="module")
def sliced_full(policy, legacy_full):
    return sao.adjust_full(policy, legacy_full, DECL)


def _same(a, b, path=""):
    """Equal to float tolerance (rel 1e-12) where numbers, equal elsewhere."""
    if isinstance(a, dict):
        assert isinstance(b, dict) and set(a) == set(b), path
        for k in a:
            _same(a[k], b[k], f"{path}/{k}")
    elif isinstance(a, (list, tuple)):
        assert len(a) == len(b), path
        for i, (x, y) in enumerate(zip(a, b)):
            _same(x, y, f"{path}[{i}]")
    elif isinstance(a, float) or isinstance(b, float):
        assert a == pytest.approx(b, rel=1e-12, abs=0), path
    else:
        assert a == b, path


@pytest.mark.slow
def test_the_full_run_equals_the_engine_change_everywhere_but_the_literal_lean_tier(legacy_full, reference_full, sliced_full):
    new, ann = sliced_full
    legacy = json_copy(legacy_full)
    # the whole run, its gate counts, every part (the template's own arithmetic included), every root
    for key in ("T", "T_base", "toffoli", "clifford", "cnot", "gate_counts", "parts", "usage", "end_to_end", "lean_grid_leaf_T",
                "rotations", "T_per_rotation", "eps", "qubits", "qubits_peak", "qubits_layout", "peak_extra", "peak_base_registers"):
        _same(new[key], reference_full[key], key)
    for tier in ("lean_grid_leaf", "forshor_scan_ir"):
        _same(new["cross_checks"][tier], reference_full["cross_checks"][tier], tier)
    # the literal Lean tier is Lean's own resource model at the pinned verifier: the option does not move it
    assert new["cross_checks"]["literal_lean"] == legacy["cross_checks"]["literal_lean"]
    assert new["literal_lean_T"] == legacy["literal_lean_T"]
    # what the option must NOT touch
    for key in ("rotations", "T_per_rotation", "eps", "qubits", "qubits_peak", "qubits_layout", "peak_extra", "layout"):
        assert new[key] == legacy[key], key
    assert new["T"] < legacy["T"] and new["T_base"] < legacy["T_base"]
    assert ann["savedT"] == legacy["T_base"] - new["T_base"] > 0
    assert new["T"] == new["T_base"] + new["rotations"] * new["T_per_rotation"]


def json_copy(x):
    return json.loads(json.dumps(x))


@pytest.mark.slow
def test_the_annotation_block_is_the_saving_level_by_level(legacy_full, sliced_full, policy):
    new, ann = sliced_full
    assert new["slicedAdd"] == ann and list(ann) == ["rule", "ruleSha256", "declaration", "sourceSha256", "savedT",
                                                      "savedClifford", "savedCnot", "perLevel"]
    assert ann["rule"] == sao.RULE and ann["ruleSha256"] == sao.rule_fingerprint()
    assert (ann["declaration"], ann["sourceSha256"]) == ("slicedAdd", "ab" * 32)
    assert ann["savedT"] == sum(r["savedT"] for r in ann["perLevel"])
    assert ann["savedClifford"] == legacy_full["clifford"] - new["clifford"] and ann["savedCnot"] == legacy_full["cnot"] - new["cnot"]
    assert all(set(r) == {"level", "width", "nodes", "sh", "neg", "count", "savedT"} and r["sh"] >= 1 and r["savedT"] > 0
               for r in ann["perLevel"])
    # per-level equality: sum over levels of the sliced callee costs == legacy - saving, for every root's levels
    cen = sao.census_of(pp_provider.of(policy).lp)
    roots = {(u["site"], u["xw"], u["zw"]): u["count"] for u in legacy_full["usage"]}
    assert sum(cen.site(*key)["T"] * k for key, k in roots.items()) == ann["savedT"]
    assert sum(r["count"] * dict(sao.op_saving("full", r["width"], r["sh"], r["neg"]))["T"] for r in ann["perLevel"]) == ann["savedT"]


@pytest.mark.slow
def test_the_single_product_board_equals_the_engine_change(eng, policy):
    view = eng.policy_view.view(policy, 2048, 0.01, "t")
    legacy = json_copy(view)
    with engine_with_sliced_adders(eng):
        ref = eng.tcost.score.score_policy(policy, 2048, 0.01)
        ref_scan = eng.tcost.score.score_policy(policy.with_widths("scan"), 2048, 0.01)
    ann = sao.adjust_view(policy, view, DECL)
    assert view["T"] == pytest.approx(ref["t_count"], rel=1e-12) and view["T"] < legacy["T"]
    assert view["gate_counts"] == ref["gate_counts"]
    assert view["t_breakdown"] == {**ref["t_breakdown"]}
    assert view["scan_cross_check"]["T"] == pytest.approx(ref_scan["t_count"], rel=1e-12)
    assert view["agree"] and view["scan_cross_check"]["agree"]            # engine 2 moves with engine 1
    assert sum(r["T"] for r in view["levels"]) == pytest.approx(view["T"], rel=1e-12)
    assert ann["savedT"] == legacy["t_breakdown"]["t_from_toffoli_class"] - view["t_breakdown"]["t_from_toffoli_class"]
    assert view["slicedAdd"] is ann
    # rotations, precision and every qubit field are the engine's own
    for key in ("qubits", "qubits_qualtran_peak", "qubits_static", "qubits_lean_static", "leaf_calls", "leaf_width"):
        assert view[key] == legacy[key], key
    assert view["t_breakdown"]["ts_per_rotation"] == legacy["t_breakdown"]["ts_per_rotation"]
    assert view["gate_counts"]["rotation"] == legacy["gate_counts"]["rotation"]


# =============================================================================================== composition with the overlays
def _hooks(policy, full, **kw):
    view_full = {k: full.get(k) for k in pricing.FULL_KEYS}
    pricing.full_hooks(policy, full, view_full, "1e-2", **kw)
    return view_full


@pytest.mark.slow
@pytest.mark.parametrize("name,kwargs", [("coherent", {}), ("readout", {"measured": True}), ("qft", {"design": "d"}),
                                         ("readoutQft", {"measured": True, "design": "d"})])
def test_the_overlays_price_the_same_sliced_currency_as_the_engine_change(eng, policy, legacy_full, reference_full, name, kwargs):
    """The readout, the QFT design and the composed price re-derive a QFT (the IQFT it removes, the native `PolicyQFT(w)` a
    family replaces) from `qft_cost`. Through `SlicedProvider` they equal the same overlays run on the engine CHANGE."""
    if kwargs.get("design") == "d":
        kwargs = {**kwargs, "design": compiled_design()}
    with engine_with_sliced_adders(eng):
        ref_full = eng.fullalg.price_full(policy, 2048, 0.01, detail=True)
        ref = _hooks(policy, ref_full, **kwargs)
    full = json_copy(legacy_full)
    got = _hooks(policy, full, sliced=DECL, **kwargs)
    assert "slicedAdd" in got and "slicedAdd" in full
    blocks = [k for k in ("readout", "qft", "readoutQft") if k in ref]
    assert blocks == ([] if name == "coherent" else ["readout", "readoutQft"] if name == "readoutQft" else [name])
    for block in blocks:
        for key in ("T", "TBase", "rotations", "tPerRotation", "eps"):
            assert got[block][key] == pytest.approx(ref[block][key], rel=1e-12), (block, key)
        # the sliced block is cheaper than the same overlay on the legacy census
    legacy = _hooks(policy, json_copy(legacy_full), **kwargs)
    for block in blocks:
        assert got[block]["T"] < legacy[block]["T"]
        assert got[block]["rotations"] == legacy[block]["rotations"] or name != "coherent"
    # the ranked price is the ranked block's own, already sliced
    ranked = mapping.ranked_price_of({k: v for k, v in got.items()})
    assert ranked["T"] == pytest.approx((ref[blocks[-1]] if blocks else reference_full)["T"], rel=1e-12)


@pytest.mark.slow
def test_the_readout_assertion_holds_only_when_both_sides_are_sliced(eng, policy, legacy_full):
    """`readout_overlay.project` asserts the coherent IQFT part equals `iqft.base + rot * rate` of `pp.qft_cost`: a sliced
    coherent result beside a legacy provider (or the reverse) is a safe failure, never a silent price."""
    from export_v2 import readout_overlay
    sliced, _ = sao.adjust_full(policy, legacy_full, DECL)
    readout_overlay.project(sao.wrap(policy), sliced)                      # both sliced
    readout_overlay.project(policy, json_copy(legacy_full))                # both legacy
    with pytest.raises(ValueError, match="exponent IQFT disagrees"):
        readout_overlay.project(policy, sliced)
    with pytest.raises(ValueError, match="exponent IQFT disagrees"):
        readout_overlay.project(sao.wrap(policy), json_copy(legacy_full))


@pytest.mark.slow
def test_the_sliced_provider_prices_a_site_and_a_qft_as_the_engine_change_does(eng, policy):
    spec = eng.fullalg.HEADLINE
    sp = sao.wrap(policy)
    with engine_with_sliced_adders(eng):
        ref = pp_provider.BandProvider(policy)
        want = {("qft", 700): ref.qft_cost(700, spec), ("pp", 701, 351): ref.site_cost(("phase_product", 701, 351), spec.negate),
                ("cpp", 351, 351): ref.site_cost(("cphase_product", 351, 351), spec.negate)}
    got = {("qft", 700): sp.qft_cost(700, spec), ("pp", 701, 351): sp.site_cost(("phase_product", 701, 351), spec.negate),
           ("cpp", 351, 351): sp.site_cost(("cphase_product", 351, 351), spec.negate)}
    assert got == want
    legacy = pp_provider.BandProvider(policy).qft_cost(700, spec)
    assert got[("qft", 700)].rot == legacy.rot and got[("qft", 700)].base < legacy.base
    assert sp == sao.wrap(policy) and hash(sp) == hash(sao.wrap(policy)) and sp != pp_provider.of(policy)
    assert sp.reserve_need(700, 700) == pp_provider.of(policy).reserve_need(700, 700)        # everything else is the base's
    with pytest.raises(ValueError, match="Qualtran adders"):
        sp.qft_cost(700, eng.fullalg.LITERAL_LEAN)


# =============================================================================================== price_views end to end
@pytest.mark.slow
def test_price_views_prices_the_pp_and_full_boards_under_the_option_and_nothing_else(eng, policy, policy_json):
    plain = pricing.price_views(policy, "t", "1e-2", ["pp", "full"], measured=True)
    got = pricing.price_views(policy, "t", "1e-2", ["pp", "full"], measured=True, sliced=DECL)
    assert "slicedAdd" not in json.dumps(plain)                      # the default call carries nothing of the option
    assert got["pp"]["slicedAdd"]["savedT"] > 0 and got["full"]["full"]["slicedAdd"]["savedT"] > 0
    assert got["pp"]["T"] < plain["pp"]["T"] and got["full"]["full"]["readout"]["T"] < plain["full"]["full"]["readout"]["T"]
    # the panels: the annotation rides at the panel (single-product numbers) and in the full run (the run's)
    verification = {"stoMirror": None, "forshorPolicy": None}
    ep = canon.epoch_of(epoch.model_of())
    panel_pp = mapping.panel_of(got["pp"], epoch=ep, row_id="r" * 40, board="pp", delta="1e-2", verification=verification)
    panel_full = mapping.panel_of(got["full"], epoch=ep, row_id="r" * 40, board="full", delta="1e-2", verification=verification)
    assert panel_pp["slicedAdd"] == got["pp"]["slicedAdd"] and panel_pp["fullRun"] is None
    assert panel_full["fullRun"]["slicedAdd"] == got["full"]["full"]["slicedAdd"] and panel_full["slicedAdd"]["rule"] == sao.RULE
    # the legacy panels have no such key anywhere
    legacy_panel = mapping.panel_of(plain["full"], epoch=ep, row_id="r" * 40, board="full", delta="1e-2", verification=verification)
    assert "slicedAdd" not in json.dumps(legacy_panel)
    # the ranked price is the readout block's T (sliced) and the Q is the engine's own
    ranked = mapping.ranked_price_of(panel_full["fullRun"])
    assert ranked["T"] == got["full"]["full"]["readout"]["T"] and ranked["qubits"] == plain["full"]["full"]["readout"]["qubits"]
    assert panel_full["fullRun"]["qubits"] == plain["full"]["full"]["qubits_peak"]
    # the full-run tables and usage the view carries are the sliced ones
    assert got["full"]["usage"] != plain["full"]["usage"]
    assert got["full"]["tables_used"] == plain["full"]["tables_used"]


def test_the_request_guard_refuses_a_leaf_beside_the_option_by_name():
    """`request.check_sliced_request` is the request's own guard; a leaf of any form is refused there as in the pricer."""
    from export_v2 import request
    good = {"declaration": "slicedAdd", "sourceSha256": "0" * 64}
    kwargs = dict(policy=SimpleNamespace(mode="m"), pair="m", hybrid=None, primitive=None, full_primitive=None, aqft=None,
                  aqft_hybrid=None, fallback=None, provider=None)
    request.check_sliced_request(good, **kwargs)
    request.check_sliced_request(good, leaf=None, **kwargs)
    with pytest.raises(ValueError, match="^R:sliced-leaf"):
        request.check_sliced_request(good, leaf=object(), **kwargs)

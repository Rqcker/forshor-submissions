"""audit/b2r-carries (2026-12-14): on the full board Lean's layout opens W - 2 carries for ANY AF-B2r scope
(`ShaveKickBoards`: `lay.car.width = W - 2`; `KickLower` zero-extends all of `lay.car` around each site), whatever the register
census. The price used W - 3 with no register kick, one under K2's exact peak where a declared threshold exceeds every width
(8,192). Documents: DL19 + G19 prints of the audit's cells A / C / M / P (no register kick) and R / F (register kicks, the
controls), predictions locked first (build_scope/m6/b2r/PREDICTIONS.md).

A / C: K2's exact peaks 8,892 / 12,984 (`CarryExact.actual_A` / `reached_C`). M / P: the same layout rule, estimates outside
K2. All derived. The G19 printer still prints W - 3 there (lane G is fixing it): those prints are refused as printed, and
bind once their Q, carries and windows are the layout's."""
import copy
import gzip
import json
from pathlib import Path

import pytest

DATA = Path(__file__).resolve().parent / "data" / "shave" / "b2r"
#: cell: (W, carries priced, Q priced, register kicks?, printed Q of the G19 print)
CELLS = {"A": (48, 46, 8892, False, 8891), "C": (47, 45, 12984, False, 12983), "M": (48, 46, 8892, False, 8891),
         "P": (44, 42, 8882, False, 8881), "R": (44, 42, 8882, True, 8882), "F": (48, 46, 8892, True, 8892)}


def _doc(cell):
    return json.loads(gzip.decompress((DATA / f"{cell}.json.gz").read_bytes()))


def _price(eng, doc):
    import intake_v2 as intake
    from export_v2 import fallback_overlay, mapping, phase_leaf, pricing, request
    provider = intake.shave_document(eng, copy.deepcopy(doc), "pp")
    opts = {"measured": doc["submitted_readout"] == "semiclassical"}
    if doc.get("submitted_phase_leaf"):
        opts["leaf"] = phase_leaf.parse_leaf(doc)
    if intake.PRIMITIVE_KEY in doc:
        opts["full_primitive"] = request.full_primitive_of(doc)
    if intake.FULL_RUN_KEY in doc:
        base, methods = fallback_overlay.split_rotations(doc[intake.FULL_RUN_KEY])
        if base:
            opts["design"] = request._shave_design_of(base)
        if methods:
            opts["fallback"] = methods
    view = pricing.price_views(provider, "b2r carries", "1e-2", ["full"], **opts)["full"]
    rank = mapping.ranked_price_of(provider.panel(view, board="full", epoch="e", row_id="0" * 40, delta="1e-2",
                                                  verification={})["fullRun"])
    return view, rank


def _as_laid_out(doc, W, car, q):
    """The print as the fixed G19 printer will print it: the layout's carries in every carrying window, Q and strict."""
    d = copy.deepcopy(doc)
    blk = d["shave_kick_full_board"]["qubits"]
    old = blk["carries"]
    blk["windows"] = {k: v + (car - old if "carries" in k else 0) for k, v in blk["windows"].items()}
    blk.update(carries=car, Q=q, strict=q + 1)
    d["qubit_label"].update(qubits=q, lean_qubits=q, qubits_strict=q + 1)
    return d


@pytest.mark.slow
@pytest.mark.parametrize("cell", sorted(CELLS))
def test_b2r_carries_are_the_layout_s_w_minus_2(cell):
    from export_v2 import engine
    W, car, q, regs, printed = CELLS[cell]
    eng = engine.load()
    doc = _doc(cell)
    assert doc["shave_kick_full_board"]["W"] == W and doc["shave_kick_full_board"]["qubits"]["Q"] == printed
    if printed != q:                                   # the G19 print's W - 3: refused as printed
        with pytest.raises(ValueError, match="R:shave-(ir|full-circuit)"):
            _price(eng, doc)
        doc = _as_laid_out(doc, W, car, q)
    view, rank = _price(eng, doc)
    kb = view["full"]["afKick"]
    assert (kb["params"]["W"], kb["carries"], kb["qubits"], kb["qubitsStrict"], rank["qubits"]) == (W, car, q, q + 1, q)
    assert (kb["regKicks"] > 0) == regs and view["shave"]["qubitsStatus"] == "derived"
    assert kb["printed"]["verified"] and kb["printed"]["printsQ"] and "carries" in kb["printed"]["checked"]


@pytest.mark.slow
@pytest.mark.parametrize("cell, kw, W, car, q", [
    # K2_20c (lanes/lean/HANDOVER_K2_20c.md): cma 4096, below the exponent width, also leaves no register kick
    ("W1", {"leaf": "cma4096"}, 47, 45, 12984),                 # = K2's j5_W1_peak_4095 (exact)
    ("W2", {"leaf": "cma4096", "measured": True}, 48, 46, 8892),  # = j5_W2_peak (exact)
    # a kicked step only, no kicked QFT: K2 proves 8,843 <= peak <= 8,882 (upper bound only); the price is the bound
    ("W3", {"measured": True, "design": {"step1": {"backend": "catalytic", "max_error": "25e-5", "max_leaf_bits": 4096}}},
     44, 42, 8882)])
def test_k2_s_threshold_4096_cells_price_the_layout_s_carries(cell, kw, W, car, q):
    from export_v2 import engine, phase_leaf, pricing, shave_provider as sp
    eng = engine.load()
    pol = json.loads((DATA.parent / "template_b15" / "template_pp.policy.json").read_text())
    pp = sp.ShavedProvider(eng.tables.Policy.from_json(pol))
    kw = dict(kw)
    if kw.pop("leaf", None):
        kw["leaf"] = phase_leaf.Leaf("cma", max_error="25e-5", max_leaf_bits=4096)
    v = pricing.price_views(pp, "x", "1e-2", ["full"], **kw)["full"]
    kb = v["full"]["afKick"]
    assert (kb["params"]["W"], kb["params"]["g"], kb["regKicks"], kb["carries"], kb["qubits"]) == (W, 0, 0, car, q)
    # derived throughout: K2_20c's peaks are not in a pin, and W3 (as K-2) is an upper bound, not exact
    assert v["shave"]["qubitsStatus"] == "derived"


TREE_CELLS = {   # K2_20d (lanes/lean/HANDOVER_K2_20d.md), the template tree: (W, g, register kicks?, carries, Q, K2's reading)
    "TW1": (47, 0, False, 45, 12984, "exact"), "TW2": (48, 0, False, 46, 8892, "exact"),
    "TW3": (44, 0, False, 42, 8882, "upper bound"), "TK2": (44, 3, True, 42, 8882, "upper bound"),
    "TF8": (45, 4, True, 43, 8886, "exact"), "TW4": (49, 4, True, 47, 8894, "exact")}


def _tree_kw(cell):
    from export_v2 import phase_leaf
    cma = phase_leaf.Leaf("cma", max_error="25e-5", max_leaf_bits=4096)
    step1 = lambda k: {"step1": {"backend": "catalytic", "max_error": "25e-5", "max_leaf_bits": k}}
    return {"TW1": {"leaf": cma}, "TW2": {"leaf": cma, "measured": True},
            "TW3": {"measured": True, "design": step1(4096)}, "TK2": {"measured": True, "design": step1(13)},
            "TF8": {"measured": True, "design": {"data": {"backend": "catalytic", "target": "exact"}}},
            "TW4": {"measured": True, "leaf": phase_leaf.Leaf("uniform"), "design": step1(13)}}[cell]


@pytest.mark.slow
@pytest.mark.parametrize("cell", sorted(TREE_CELLS))
def test_k2_s_tree_cells_price_the_tree_s_own_census(cell):
    from export_v2 import engine, pricing, shave_provider as sp
    eng = engine.load()
    raw = json.loads(gzip.decompress((DATA.parent / "dl19" / "T-4.json.gz").read_bytes()))["raw"]   # DL19's template tree
    pt = sp.ShavedTreeProvider.of_raw(raw)
    W, g, regs, car, q, _k2 = TREE_CELLS[cell]
    v = pricing.price_views(pt, "x", "1e-2", ["full"], **_tree_kw(cell))["full"]
    kb = v["full"]["afKick"]
    assert (kb["params"]["W"], kb["params"]["g"], kb["regKicks"] > 0, kb["carries"], kb["qubits"]) == (W, g, regs, car, q)
    assert v["shave"]["qubitsStatus"] == "derived"            # K2_20d is not in a pin; TW3 / TK2 are upper bounds only
    if cell == "TW4":
        # the mixed tree cell is the tree's own: W 49 and 8,894, not the policy board's W 48 and 8,892 (no reuse)
        pol = sp.ShavedProvider(eng.tables.Policy.from_json(
            json.loads((DATA.parent / "template_b15" / "template_pp.policy.json").read_text())))
        pv = pricing.price_views(pol, "x", "1e-2", ["full"], **_tree_kw(cell))["full"]["full"]["afKick"]
        assert (pv["params"]["W"], pv["qubits"]) == (48, 8892) and pv["sites"] != kb["sites"]

"""#17h, DL19 original PrintCuts.lean outputs. D = declared, M = the same cuts from a driver and two members.
The old printer hits B2. Only after checking that refusal, use the existing status-only adapter; no edits to Q.
"""
import gzip
import json
import sys
from collections import Counter
from fractions import Fraction
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
DATA = HERE / "data" / "shave" / "cuts19"
DELTA = "1e-2"
CAT = {"comparator": {"backend": "catalytic", "target": "exact"}}
# Independent projection on ccc4ea9: manually grouped slots + hybrid_census.twiddles, no scoped_roots.
# Same peak on the two boards, different census and T. Suffixes: s/c readout, b/f Step 3.
EXPECTED = {
    "Psb": (172326756420, 31723355339361.848), "Psf": (170113286070, 31319602259457.758),
    "Pcb": (172331769786, 31724268269477.27), "Pcf": (170118299436, 31320515189622.008),
    "Tsb": (185471870220, 34079192623161.848), "Tsf": (182204952930, 33484511953677.758),
    "Tcb": (185477333193, 34080185863120.27), "Tcf": (182210415903, 33485505193685.008),
}


def test_cut_widths_and_multiplicity_match_the_grown_census_minus_extensions():
    from export_v2 import hybrid_census, shave_provider
    for width in (1, 2, 3, 4, 7, 8, 19, 45, 92, 2049, 2050, 2347):
        for cutoff in (None, 1, 2, 4, 45, 2347):
            row = {"template": "approx_qft" if cutoff else "qft", "xw": width, "t": cutoff}
            got = Counter()
            for x, z, calls in shave_provider.hybrid_twiddles(row):
                got[x + 1, z + 1] += calls
            assert got == hybrid_census.twiddles(width, cutoff)


@pytest.mark.parametrize("cat,car,measured,coherent", [(46, 46, 4492, 8587), (49, 47, 4496, 8591)])
def test_leaf_form_peaks_at_w49(cat, car, measured, coherent):
    """K20c / Tree17hPeak: only the controlled load and (coherent) exponent IQFT determine the peak."""
    from export_v2 import shave_kick_scoped as scoped
    for readout, base, q in [("semiclassical", 4399, measured), ("coherent", 4095 + 4398, coherent)]:
        iqft = readout == "coherent"
        win = {"any": True, "ctrl_kick": True, "qft_kick": iqft}
        assert base + cat + max(scoped._windows("hybrid", readout, car, win, iqft).values()) == q


def document(cell):
    with gzip.open(DATA / f"{cell}.json.gz") as f:
        return json.load(f)


def price(doc):
    import intake_v2
    from export_v2 import engine, mapping, pricing, request
    from tree_route import verify
    leaf = intake_v2.compiled_leaf(doc)
    if "raw" in doc:
        pp, record = verify.shave_tree_priced(doc, "full", {"form": leaf.form} if leaf else None)
        return pp, record["prices"][DELTA]
    pp = intake_v2.shave_document(engine.load(), doc, "pp")
    options = {"measured": doc["submitted_readout"] == "semiclassical", "hybrid": True}
    if leaf and leaf.printed:
        options["leaf"] = leaf
    if intake_v2.PRIMITIVE_KEY in doc:
        options["full_primitive"] = request.full_primitive_of(doc)
    if intake_v2.FULL_RUN_KEY in doc:
        options["design"] = request._shave_design_of(doc[intake_v2.FULL_RUN_KEY])
    view = pricing.price_views(pp, "cuts", DELTA, ["full"], **options)["full"]
    panel = pp.panel(view, board="full", epoch="e", row_id="0" * 40, delta=DELTA, verification={})
    rank = mapping.ranked_price_of(panel["fullRun"])
    assert view["shave"]["tStrict"] == view["full"]["afKick"]["tStrict"]
    return pp, {**view["shave"], **rank}


def bind(cell):
    from dl18_b2 import B2_REFUSAL, relabelled
    from export_v2 import shave_ir
    doc = document(cell)
    # Check the raw print at the B2 gate without performing a second full IR replay for each document.
    fb = doc.get("full_board", doc)
    readout = doc["submitted_readout"]
    why = shave_ir.full_circuit_check(fb["qubit_label"], readout, "hybrid", 4399 if readout == "semiclassical" else 8495,
                                      certificate=fb["certificate"], tree="raw" in doc, variant="cut", kick=True,
                                      kick_lowerer=doc["shave_kick_full_board"]["lowerer"])
    assert B2_REFUSAL in why
    return price(relabelled(doc))


def kick(pp, readout, *, threshold=None, partial=False):
    from export_v2 import phase_leaf, shave_kick_scoped as scoped
    if partial:
        scopes = scoped.scopes_of(design=CAT, standalone=False)
    else:
        leaf = phase_leaf.Leaf("cma", max_error="25e-5", max_leaf_bits=threshold) if threshold else phase_leaf.Leaf("uniform")
        scopes = scoped.scopes_of(leaf=leaf, standalone=False)
    return scoped.price_scoped(pp, "hybrid", readout, scopes, route=pp.scaled_route)


@pytest.mark.slow
@pytest.mark.parametrize("board", ["P", "T"])
@pytest.mark.parametrize("readout", ["semiclassical", "coherent"])
@pytest.mark.parametrize("step", ["borrowed_helper", "flag_carry"])
def test_declared_and_driver_merged_cut_runs(board, readout, step):
    from export_v2 import shave_ir
    cell = board + readout[0] + step[0]
    explicit, driven = document(cell + "D"), document(cell + "M")
    left, right = explicit.get("full_board", explicit), driven.get("full_board", driven)
    assert left["cut_ledger"] == right["cut_ledger"] and left["shave_ir"] == right["shave_ir"]
    assert set(driven["submitted_hybrid_approx_ct"]) == {"schema", "wide", "low"}
    pp, rank = bind(cell + "D")
    merged, other = bind(cell + "M")
    assert not pp.hybrid_driver and merged.hybrid_driver
    assert pp.hybrid_step3 == merged.hybrid_step3 == step and pp.hybrid_cuts == merged.hybrid_cuts
    kb = kick(pp, readout)
    sites, total_t = EXPECTED[cell]
    assert kb["sites"] == sites and kb["T"] == pytest.approx(total_t, rel=1e-14)
    assert kb["params"]["W"] == 48
    for provider, row in [(pp, rank), (merged, other)]:
        assert provider.ir_agreement["certificate"] == "derived"
        assert row["qubitsStatus"] == shave_ir.DERIVED
        assert row["proofs"]["hybrid"]["label"] is None
        assert (row["qubits"], row["T"]) == (kb["qubits"], kb["T"])
    budget = {k: Fraction(v) for k, v in kb["budget"].items()}
    assert budget["claimed"] == 4095 * Fraction(kb["cutLedger"]["perRound"]) > 0
    assert budget["claimed"] + budget["prep"] + 2 * budget["b2Share"] == budget["pool"] == Fraction(1, 200)
    assert budget["synthesis"] == kb["rsRotations"] * Fraction(kb["eps"])
    assert budget["total"] == sum(budget[k] for k in ("claimed", "prep", "rounding", "synthesis")) <= budget["pool"]
    assert kb["tStrict"] == rank["T"] + kb["sites"] and kb["qubitsStrict"] == rank["qubits"] + 1
    assert kb["carries"] == kb["params"]["W"] - 3
    assert kb["qubits"] == (4399 + 1 if readout == "semiclassical" else 4095 + 4398 + 2) + kb["catalystQubits"] + kb["carries"]


@pytest.mark.slow
@pytest.mark.parametrize("cell", ["P4096", "T4096", "Pclassic", "Tpartial", "PH-pp-cut"])
def test_cut_specific_cases(cell):
    if cell == "PH-pp-cut":
        # COMPAT #24 (ForShor@183ae1ce `KickDoc.attestRoute`): this B-pp print carries route A's kick lowerer, so it is
        # refused before pricing; a B route is declaration-only and derived.
        with pytest.raises(ValueError, match="a scaled B route must be declaration-only and derived"):
            bind(cell)
        return
    pp, row = bind(cell)
    no_regs = cell.endswith("4096")
    partial = cell in ("Tpartial", "PH-pp-cut")
    kb = kick(pp, "semiclassical", threshold=4096 if no_regs else None, partial=partial)
    assert (row["qubits"], row["T"]) == (kb["qubits"], kb["T"])
    if no_regs:
        assert not kb["regKicks"] and kb["carries"] == kb["params"]["W"] - 2
        assert kb["qubits"] == 4399 + kb["params"]["W"] + kb["carries"] + 1
        assert pp.kick_price("full", "b2r", mstar=4096)["T"] == kb["T"]
    if cell == "Tpartial":
        assert kb["regKicks"] and set(kb["scopes"]) == {"qftComparator"}
    if cell == "Pclassic":
        assert kb["T"] == pytest.approx(41667499710436.09, rel=1e-14)


def test_wrong_circuit_or_figure_cannot_bind():
    import intake_v2
    from export_v2 import engine, shave_provider as sp, shave_kick_scoped as scoped, shave_ir
    policy, tree = document("PsbD"), document("TsbD")
    pp = sp.ShavedProvider(intake_v2.policy_from_shave_document(engine.load(), policy), comparator="hybrid")
    tp = sp.ShavedTreeProvider.of_raw(tree["raw"], comparator="hybrid")
    plain = pp.kick_price("full", "b2u")
    intake_v2.bind_shave_hybrid_options(pp, policy, None)
    intake_v2.bind_shave_hybrid_options(tp, tree["full_board"], None)
    scopes = scoped.scopes_of("catalytic-b2", standalone=False)
    cut, tree_cut = (scoped.price_scoped(p, "hybrid", "semiclassical", scopes) for p in (pp, tp))
    assert cut["T"] < plain["T"] and cut["sites"] != plain["sites"]
    assert cut["T"] != tree_cut["T"] and cut["sites"] != tree_cut["sites"]
    for doc, kb, wrong in [(policy, cut, plain), (tree, tree_cut, cut)]:
        original = doc["shave_kick_full_board"]
        q = kb["qubits"]
        for change in ({"W": kb["params"]["W"] + 1}, {"qubits": {"Q": q + 1, "strict": q + 1}},
                       {"qubits": {"Q": None}}, {"census": {"sites": wrong["sites"]}}):
            with pytest.raises(ValueError, match="R:shave-ir"):
                scoped.check_full_document({**original, **change}, scopes, "hybrid", "semiclassical",
                                           tree=doc is tree, priced=kb)
        label = (doc.get("full_board") or doc)["qubit_label"]
        assert shave_ir.kick_headline_check({**label, "qubits_plain": label["qubits"], "qubits": q + 1,
                                             "lean_qubits": q, "qubits_strict": q + 1}, q, q + 1)


@pytest.mark.slow
@pytest.mark.parametrize("cell", ["Pnum", "Tnum"])
def test_g19_numbers_on_a_cut_outside_the_kicked_family(cell):
    """DL19 + G19 prints the uncut comparator census: still correct for a data-only cut."""
    from export_v2 import shave_kick_scoped as scoped
    doc = document(cell)
    pp, rank = price(doc)
    kb = kick(pp, "semiclassical", partial=True)
    printed = doc["shave_kick_full_board"]
    assert printed["qubits"]["Q"] == rank["qubits"] == kb["qubits"]
    assert printed["W"] == kb["params"]["W"] and printed["g"] == kb["params"]["g"]
    # G19 omits the data-only cut from the share; the actual rounding fits even after charging the cut.
    rounded = printed["rounding"]["bound"]
    assert Fraction(rounded["num"], rounded["den"]) == Fraction(kb["budget"]["rounding"])
    assert Fraction(kb["budget"]["rounding"]) <= Fraction(kb["budget"]["b2Share"]) < Fraction(9, 4000)
    for field in ("W", "Q"):
        bad = document(cell)
        block = bad["shave_kick_full_board"]
        target = block if field == "W" else block["qubits"]
        target[field] += 1
        with pytest.raises(ValueError, match="R:shave-ir"):
            scoped.check_full_document(block, scoped.scopes_of(design=CAT, standalone=False), "hybrid",
                                       "semiclassical", tree="raw" in doc, priced=kb)


@pytest.mark.slow
def test_g19_uncut_census_on_a_kicked_cut_is_refused():
    with pytest.raises(ValueError, match=r"R:shave-ir: .*census.sites"):
        price(document("Pwrong"))


def test_driver_mismatch_budget_and_other_compositions_still_refuse():
    import intake_v2
    from export_v2 import engine, hybrid_census, pricing, shave_provider as sp
    doc = document("PsbM")
    pp = sp.ShavedProvider(intake_v2.policy_from_shave_document(engine.load(), doc), comparator="hybrid")
    intake_v2.bind_shave_hybrid_options(pp, doc, None)
    doc["submitted_aqft_driver"]["work"]["t"] += 1
    with pytest.raises(intake_v2.Refused, match="R:shave-hybrid"):
        intake_v2.bind_shave_hybrid_options(pp, doc, None)
    for cell in ("PsbM", "TsbM"):
        for slot in ("t1", "t2", "t5"):
            doc = document(cell)
            block = doc.get("full_board", doc)
            del block["cut_ledger"]["declaration"][slot]
            with pytest.raises(intake_v2.Refused, match="R:shave-hybrid"):
                intake_v2.bind_shave_hybrid_options(pp, block, None)
    tree = document("TsbM")
    tree["submitted_aqft_driver"]["work"]["t"] += 1
    with pytest.raises(intake_v2.Refused, match="effective cut hybrid"):
        intake_v2.shave_tree_document(tree, tree["raw"])
    band = {"work": {"backend": "ross_selinger", "target": "approximate", "max_error": "25e-5"}}
    # This driver's work slots are already cut; an additional work band is still refused.
    with pytest.raises(ValueError, match="R:cmp-approx-stacked"):
        pricing.price_views(pp, "cuts", DELTA, ["full"], hybrid=True, measured=True, design={**CAT, **band})
    pp.set_hybrid(cuts=hybrid_census.Cutoffs(low=2))
    with pytest.raises(ValueError, match="R:shave-hybrid"):
        pp.kick_price("full", "b2u")

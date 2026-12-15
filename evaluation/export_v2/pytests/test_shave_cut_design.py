"""#17h parity. DL19 policyMainFull/treePolicyMainFull output, not relabelled on disk.
DL19's shave_qft_band rule stops the band cases before printing in the menu. Those two
printer-path cases are diagnostic coverage of the consumer, not evidence of Lean admission.
"""
import gzip
import json
import sys
from fractions import Fraction
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
DATA = HERE / "data" / "shave"
CAT = {"backend": "catalytic", "target": "exact"}
BAND = {"backend": "ross_selinger", "target": "approximate", "max_error": "25e-5"}
DELTA = "1e-2"


def load(cell, directory="cutparity"):
    with gzip.open(DATA / directory / f"{cell}.json.gz") as stream:
        return json.load(stream)


def panel(pp, design, methods, measured=True, leaf=None):
    from export_v2 import mapping, pricing
    view = pricing.price_views(pp, "cut design", DELTA, ["full"], measured=measured, hybrid=True,
                               design=design, fallback=methods, leaf=leaf)["full"]
    doc = pp.panel(view, board="full", epoch="e", row_id="0" * 40, delta=DELTA, verification={})
    full = doc["fullRun"]
    rank = mapping.ranked_price_of(full)
    row = mapping.row_of(doc, origin="submission", name="cut", created_at="", pull_request_url=None,
                         submission_id=None, detail="")
    assert row["T"] == rank["T"] and row["qubits"] == rank["qubits"] == view["shave"]["qubits"]
    assert row.get("tKind") == ("expected" if "expected" in full else None)
    assert view["shave"]["qubitsStatus"] == "derived" and view["shave"]["qubitsStrict"] == rank["qubits"] + 1
    assert view["shave"]["tStrict"] == rank["T"] + full["afKick"]["sites"]
    return full, rank


@pytest.mark.slow
@pytest.mark.parametrize("board", ["P", "T"])
@pytest.mark.parametrize("case", ["direct", "band", "both", "mixed"])
def test_cut_design_prints(board, case):
    import intake_v2
    from dl18_b2 import B2_REFUSAL, needs_relabel, relabelled
    from export_v2 import engine, mapping, shave_cut_design, shave_ir, shave_qft_band
    from tree_route import verify
    doc = load(board + case)
    fb = doc.get("full_board", doc)
    if needs_relabel(doc):
        assert B2_REFUSAL in shave_ir.full_circuit_check(fb["qubit_label"], "semiclassical", "hybrid", 4399,
                                                         kick=True, variant="cut", certificate=fb["certificate"])
        doc = relabelled(doc)
    design, methods = shave_cut_design.selection(doc)
    if board == "T":
        pp, rec = verify.shave_tree_priced(doc, "full")
    else:
        pp = intake_v2.shave_document(engine.load(), doc, "pp")
    full, rank = panel(pp, design, methods)
    kb = full["afKick"]
    if board == "T":
        assert rec["prices"][DELTA]["T"] == rank["T"]
    assert pp.ir_agreement["certificate"] == "derived"
    assert (kb["params"]["W"], kb["params"]["g"], kb["carries"], rank["qubits"]) == (48, 4, 46, 4493)
    assert kb["sites"] == (60714075240 if board == "P" else 55297725210)
    ledger = {k: Fraction(v) for k, v in kb["budget"].items()}
    assert ledger["claimed"] == ledger["cutClaim"] + ledger["bandClaim"]
    assert ledger["claimed"] + ledger["prep"] + ledger["synthesisBudget"] + ledger["b2Share"] == Fraction(1, 200)
    assert ledger["total"] <= ledger["pool"] and ledger["rounding"] <= ledger["b2Share"]
    assert sum(kb["rotationCounts"].values()) == kb["rsRotations"]
    if case in ("band", "both"):
        family = kb["qftBand"]["work"]
        assert family["sites"] == [{"width": 2347, "calls": 8190}]
        assert family["cut"] == 35 and ledger["bandClaim"] == Fraction(1, 4000)
        assert Fraction(family["bound"]) <= ledger["bandClaim"] < shave_qft_band.family_error(2347, 8190, 34)
    if methods:
        synthesis = full["synthesis"]
        assert Fraction(synthesis["epsExact"]) == ledger["synthesisBudget"] / kb["rsRotations"]
        assert synthesis["catalystPrep"]["rotations"] == 45
        assert Fraction(synthesis["catalystPrep"]["prepBudget"]) == ledger["prep"]
        assert rank["tKind"] == "expected" and rank["baseT"] == kb["T"]
        with pytest.raises(ValueError, match="add up"):
            mapping.ranked_price_of(dict(full, expected=dict(rank, baseT=0)))
        if case == "mixed":
            assert synthesis["sites"]["step4"]["method"] == "direct"
            assert synthesis["sites"]["step4"]["rotations"] == kb["rotationCounts"]["step4"] > 0
            assert synthesis["sites"]["rest"]["method"] == "mixed_fallback"
    with pytest.raises(ValueError, match="disagree with the print"):
        panel(pp, design, {"global": "fallback"})


@pytest.fixture(scope="module")
def provider():
    import intake_v2
    from export_v2 import engine, shave_provider
    doc = load("Pnum", "cuts19")
    pp = shave_provider.ShavedProvider(intake_v2.policy_from_shave_document(engine.load(), doc), comparator="hybrid")
    intake_v2.bind_shave_hybrid_options(pp, doc, None)
    return pp


def test_refusals(provider):
    from export_v2 import pricing
    for design, methods in [({"data": BAND}, None), ({"scratch": BAND}, None), ({"exponent": BAND}, None),
                            ({"comparator": BAND, "work": CAT}, None), ({}, {"comparator": "direct"}),
                            ({}, {"exponent": "direct"}), ({}, {"step4": "unknown"}),
                            ({"work": dict(BAND, max_error="5e-3")}, None),
                            ({"data": dict(BAND, backend="catalytic")}, None)]:
        with pytest.raises(ValueError, match="R:shave-design"):
            pricing.price_views(provider, "bad", DELTA, ["full"], hybrid=True, measured=True,
                                design={"comparator": CAT, **design}, fallback=methods)
    # The band alone fits by 5e-8; the effective data cut's 9.07e-8 consumes that margin.
    with pytest.raises(ValueError, match="R:budget"):
        panel(provider, {"work": dict(BAND, max_error="499995e-8"), "comparator": CAT}, None)


def test_tree_coherent_exponent_and_step_methods_survive_the_split():
    from tree_route import verify
    doc = load("Tnum", "cuts19")
    doc["submitted_readout"] = "coherent"
    body = doc["submitted_full_run"]["design"]
    body["qft"] = {"exponent": {"backend": "ross_selinger", "target": "exact", "rotation_backend": "fallback"}}
    body["phase_product"] = {"step4": {"backend": "direct"}}
    opts = verify._tree_kick_options(doc, "full", {"form": "uniform"})
    assert opts["design"]["exponent"]["target"] == "exact"
    assert opts["fallback"] == {"step4": "direct", "exponent": "fallback"}


def test_methods_and_coherent_band(provider):
    from export_v2 import shave_qft_band
    design = {"comparator": CAT, "exponent": BAND, "work": BAND}
    methods = {"global": "direct", "exponent": "fallback", "work": "mixed_fallback", "step2": "ross_selinger"}
    full, rank = panel(provider, design, methods, measured=False)
    kb = full["afKick"]
    sites = full["synthesis"]["sites"]
    assert sites["step2"]["method"] == "ross_selinger"
    assert sites["exponent"]["method"] == "fallback" and sites["work"]["method"] == "mixed_fallback"
    assert sum(v["rotations"] for v in sites.values()) == kb["rsRotations"]
    c = kb["qftBand"]["exponent"]["cut"]
    assert sites["exponent"]["rotations"] == provider.tcost(shave_qft_band.census(provider, 4095, c, "j5")).rot
    assert rank["qubits"] == kb["qubits"] and rank["T"] != kb["T"]


def test_member_band_and_print_mismatches(provider):
    from export_v2 import shave_cut_design as cut, shave_kick_scoped as scoped
    comparator = {"comparator": dict(BAND, backend="catalytic")}
    plan = cut.resolve(provider, comparator, {}, True)
    member = plan["bands"]["comparator"]
    assert member["cut"] == 37
    # LowM is always exact: two work-width calls per round in the band, not four.
    assert member["sites"] == [{"width": 2049, "calls": 24570}, {"width": 2050, "calls": 16380},
                               {"width": 2347, "calls": 8190}]
    roots, _ = scoped.scoped_roots(provider, "hybrid", "semiclassical", bands=plan["bands"])
    assert max(x for (_, kind, x, *_), _ in roots.items() if kind == "ctm") > 37
    assert max(x for (s, kind, x, *_), _ in roots.items() if s == "qftComparator" and kind == "ct") == 37
    bands = cut.resolve(provider, {"work": BAND, "comparator": CAT}, {}, True)["bands"]
    row = {"family": "work", "cut": 35, "max_error": "25e-5", "sites": [{"w": 2347, "calls": 8190}]}
    cut.check_bands({"families": [row]}, bands)
    for bad in [[], [row, row], [dict(row, cut=36)], [dict(row, sites=[{"w": 2049, "calls": 8190}])]]:
        with pytest.raises(ValueError, match="R:shave-ir"):
            cut.check_bands({"families": bad}, bands)


def test_band_truncates_before_kick_choice(provider):
    from export_v2 import phase_leaf, shave_kick_scoped as scoped
    leaf = phase_leaf.Leaf("uniform")
    base = scoped.price_scoped(provider, "hybrid", "semiclassical", scoped.scopes_of(leaf=leaf, standalone=False))
    full, rank = panel(provider, {"work": BAND}, None, leaf=leaf)
    kb = full["afKick"]
    assert kb["sites"] < base["sites"] and kb["T"] < base["T"]
    assert rank["qubits"] == 4400 + 2 * (kb["params"]["W"] - 3)
    assert Fraction(kb["budget"]["rounding"]) <= Fraction(kb["budget"]["b2Share"]) < 2 * Fraction(kb["budget"]["rounding"])

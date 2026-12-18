"""D1tree work_ledger/work_charge: a printed work band occupies the two otherwise free CT slots."""
from fractions import Fraction
from pathlib import Path
import gzip
import json

import pytest


def inputs(board, case="band"):
    path = Path(__file__).parent / "data/shave/cutparity" / f"{board}{case}.json.gz"
    with gzip.open(path) as stream:
        return json.load(stream)


def folded(doc):
    # Reader unit control only. This does not fabricate a new IR or a verified submission.
    from export_v2 import comparator_overlay as co
    fb = doc.get("full_board", doc)
    fb["cut_ledger"]["declaration"].update(t1={"cut": "truncated", "t": 35}, t5={"cut": "truncated", "t": 35})
    work = 8190 * co.ct_bound(2347, 35)
    data = 8190 * co.ct_bound(2049, 45)
    doc["qft_band"] = {"declared_cuts": doc["submitted_hybrid_approx_ct"], "effective_cuts": fb["cut_ledger"]["declaration"],
                       "charge": {"declared_ledger": str(data), "effective_ledger": str(data + work),
                                  "claimed": str(data + Fraction(1, 4000))},
                       "families": [{"family": "work", "cut": 35, "max_error": "25e-5", "bound": str(work),
                                     "sites": [{"w": 2347, "calls": 8190}]}]}
    return doc


def bind(doc):
    import intake_v2
    from export_v2 import engine, shave_provider as sp
    tree = "raw" in doc
    pp = (sp.ShavedTreeProvider.of_raw(doc["raw"]) if tree else
          sp.ShavedProvider(intake_v2.policy_from_shave_document(engine.load(), doc)))
    intake_v2.bind_shave_hybrid_options(pp, doc.get("full_board", doc), None, tree_doc=doc if tree else None)
    intake_v2.bind_shave_route(pp, doc, None)
    return pp


@pytest.mark.parametrize("board", ["P", "T"])
def test_folded_work_has_identical_roots_and_one_ceiling(board):
    from export_v2 import comparator_overlay as co, shave_cut_design as cut, shave_kick_scoped as scoped
    raw = inputs(board)
    original = bind(raw)
    pp = bind(folded(inputs(board)))
    assert pp.original_work_cuts == original.hybrid_cuts
    scopes = scoped.scopes_of(design=pp.cut_selection[0], standalone=False)
    run = "semiclassical"
    plan = cut.resolve(original, *original.cut_selection, True)
    resolved = cut.resolve(pp, *pp.cut_selection, True)
    roots, plain = scoped.scoped_roots(original, "hybrid", run, bands=plan["bands"])
    explicit, effective = scoped.scoped_roots(pp, "hybrid", run)
    assert roots == explicit
    work = 8190 * co.ct_bound(2347, 35)
    reserved = Fraction(plain["cutLedger"]["total"]) + Fraction(1, 4000)
    assert Fraction(effective["cutLedger"]["total"]) + Fraction(1, 4000) - work == reserved
    price = scoped.price_scoped(pp, "hybrid", run, scopes, cut_design=resolved)
    budget = {k: Fraction(v) for k, v in price["budget"].items()}
    assert budget["claimed"] == reserved == budget["effectiveCutBound"] + budget["bandSlack"]
    assert budget["foldedWorkBound"] == work
    assert budget["b2Share"] == budget["synthesisBudget"] == (Fraction(9, 2000) - reserved) / 2
    assert (price["params"]["W"], price["params"]["g"], price["qubits"]) == (48, 4, 4493)
    assert price["rsRotations"] == (325120383314 if board == "P" else 355187552264)

    def rat(value):
        return {"num": value.numerator, "den": value.denominator}

    wrong = dict(raw["shave_kick_full_board"], rounding={"bound": rat(budget["rounding"]),
                 "claim": rat(budget["b2Share"]), "claimed": rat(reserved + work)})
    with pytest.raises(ValueError, match="R:shave-ir.*claimed"):
        scoped.check_full_document(wrong, scopes, "hybrid", run, tree=board == "T", priced=price)


def test_original_overlap_and_bad_effective_slots_refused():
    import intake_v2
    from export_v2 import shave_cut_design as cut
    for slot in ("t1", "t5"):
        doc = folded(inputs("P"))
        doc["submitted_hybrid_approx_ct"][slot] = {"cut": "truncated", "t": 35}
        with pytest.raises(intake_v2.Refused, match="stacked"):
            bind(doc)
        doc = folded(inputs("T"))
        del doc["full_board"]["cut_ledger"]["declaration"][slot]
        with pytest.raises(intake_v2.Refused, match="effective slots"):
            bind(doc)
    doc = folded(inputs("P"))
    for slot in ("t1", "t5"):
        doc["cut_ledger"]["declaration"][slot]["t"] = 36
    pp = bind(doc)
    with pytest.raises(ValueError, match="least fitting"):
        cut.resolve(pp, *pp.cut_selection, True)


@pytest.mark.parametrize("key", ["claimed", "effective_ledger", "declared_ledger"])
def test_work_band_debit_must_equal_the_checked_charge(key):
    doc = folded(inputs("P"))
    doc["qft_band"]["charge"][key] = "1/4000"
    pp = bind(doc)
    with pytest.raises(ValueError, match="single charge"):
        pp.hybrid(0.01)

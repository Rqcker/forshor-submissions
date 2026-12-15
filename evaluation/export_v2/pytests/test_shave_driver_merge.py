"""lanes/D1tree/DriverMerge.md: on the HRS-PP-hybrid a driver's cuts are merged into ONE effective cut record
(`AqftDriver.mergeInto c.aqft (canon c.approxCT)`), printed as `cut_ledger.declaration` and routed into the cut templates;
`submitted_hybrid_approx_ct` may carry only the declared members. The intake binds the effective record (and the shave_ir
agreement is held to it), on both boards and either Step 3. DL19 prints (shipped path, no build; m6/drivermerge):
PDM (policy, driver work directCT 45), PDM2 (+ declared t2 leadingBit 85), TDM (tree, flag-carry, the driver), TDM2 (+ t2).
Predictions locked first (m6/drivermerge/PREDICTIONS.md)."""
import copy
import gzip
import json
from pathlib import Path

import pytest

DATA = Path(__file__).resolve().parent / "data" / "shave" / "drivermerge"
MERGED = {"t1": ["leading_bit", 45], "t5": ["leading_bit", 45]}
CELLS = {   # cell: (tree, effective cuts, certificate)
    "PDM": (False, MERGED, "Shor.IR.HRSHybrid.ShaveCert.afCutHybrid_measured"),
    "PDM2": (False, {**MERGED, "t2": ["leading_bit", 85]}, "Shor.IR.HRSHybrid.ShaveCert.afCutHybrid_measured"),
    "TDM": (True, MERGED, "Shor.IR.HRSHybrid.ShaveCert.afTreeCutHybrid_measured"),
    "TDM2": (True, {**MERGED, "t2": ["leading_bit", 85]}, "Shor.IR.HRSHybrid.ShaveCert.afTreeCutHybrid_measured"),
}


def _doc(cell):
    return json.loads(gzip.decompress((DATA / f"{cell}.json.gz").read_bytes()))


def _cuts(provider):
    c = provider.hybrid_cuts
    return {k: list(v) for k, v in (vars(c) if hasattr(c, "__dict__") else c._asdict()).items() if v is not None}


def _price(eng, cell, doc):
    import intake_v2
    from export_v2 import mapping, pricing
    from tree_route import verify
    tree = CELLS[cell][0]
    if tree:
        p, rec = verify.shave_tree_priced(doc, "full", None)
        pr = rec["prices"]["1e-2"]
        return p, pr["qubits"], pr["qubitsStatus"], p.ir_agreement.get("certificate")
    p = intake_v2.shave_document(eng, copy.deepcopy(doc), "pp")
    intake_v2.bind_shave_hybrid_options(p, doc, None)
    v = pricing.price_views(p, "x", "1e-2", ["full"], measured=True, hybrid=True)["full"]
    r = mapping.ranked_price_of(p.panel(v, board="full", epoch="e", row_id="r" * 44, delta="1e-2", verification={})["fullRun"])
    return p, r["qubits"], v["shave"]["qubitsStatus"], v["shave"]["certificate"]


@pytest.mark.slow
@pytest.mark.parametrize("cell", sorted(CELLS))
def test_the_effective_cut_record_binds_on_either_board(cell):
    from export_v2 import engine
    eng = engine.load()
    doc = _doc(cell)
    tree, cuts, cert = CELLS[cell]
    if cell == "PDM2":     # the top level carries the declared member only; the ledger the merge
        assert set(doc["submitted_hybrid_approx_ct"]) - {"schema"} == {"t2"}
    p, q, status, got = _price(eng, cell, doc)
    assert (q, status, got, p.hybrid_variant) == (4399, "lean-certified", cert, "cut")
    assert _cuts(p) == cuts


def test_the_binding_reads_the_ledger_and_holds_the_driver_and_the_declaration():
    import intake_v2

    class P:
        def set_hybrid(self, step3=None, cuts=None):
            self.step3, self.cuts = step3, cuts
    doc = _doc("PDM2")
    p = P()
    intake_v2.bind_shave_hybrid_options(p, doc, None)
    assert p.cuts == doc["cut_ledger"]["declaration"] and p.hybrid_driver
    # a ledger that drops the driver's cuts, or a declared member it does not carry, or no ledger: refused
    for f in (lambda d: d["cut_ledger"]["declaration"].pop("t1"),
              lambda d: d["cut_ledger"]["declaration"].pop("t2"),
              lambda d: d.pop("cut_ledger")):
        bad = copy.deepcopy(doc)
        f(bad)
        with pytest.raises(intake_v2.Refused, match="R:shave-hybrid"):
            intake_v2.bind_shave_hybrid_options(P(), bad, None)
    # without a driver the ledger must be the declaration exactly
    nod = copy.deepcopy(doc)
    nod.pop("submitted_aqft_driver")
    with pytest.raises(intake_v2.Refused, match="R:shave-hybrid"):
        intake_v2.bind_shave_hybrid_options(P(), nod, None)

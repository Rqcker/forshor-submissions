"""#27k lifted at DL19 (ForShor af/build19 `7b07dd5fb`, frozen and uploaded; lanes/lean/HANDOVER_SUBS_27k19.md): the tree's
HRS-PP-hybrid in kick form passes the gate and is priced on the tree route (`tree_route.verify.shave_tree_priced`, the path
`verify` takes) with lane K2's correctness certificate, the plain core only; the peak stays derived.

Prints: `forshor_shave_menu_pilot <cell>` on wb-frozen-DL19 (template tree, n = 2048), predictions locked first
(build_scope/m6/print19/PREDICTIONS_27k.md). DL19 has no G19 printer fix, so every kick-form label headlines `qubits_status`
"Lean-certified" beside `theorem: none (derived)`: as printed the route refuses it (PREAUDIT B2); bound here as the fixed
printer labels it (`dl18_b2.relabelled`). Lane G's print of the same cells will hold the Q below to a printed figure."""
import gzip
import json
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
DATA = HERE / "data" / "shave" / "dl19"

#: cell: (leaf, Q priced, full-board certificate)
CELLS = {
    "T-17u": ({"form": "uniform"}, 8587, "Shor.AF.tree_hybrid_coherent_kick"),
    "T-17c": ({"form": "cma"}, 8591, "Shor.AF.tree_hybrid_coherent_kick"),
    "T-17b": (None, 8587, "Shor.AF.tree_hybrid_coherent_kick"),              # catalyticB2
    "T-17s": (None, 4486, "Shor.AF.tree_hybrid_measured_kick"),              # a catalytic step1
    "T-17f": (None, 4493, "Shor.AF.tree_hybrid_measured_kick"),              # a catalytic comparator family
    "T-4": (None, 12980, "Shor.AF.j5_tree_coherent_kick"),                   # the tree J5, catalyticB2
}


def _doc(cell):
    return json.loads(gzip.decompress((DATA / f"{cell}.json.gz").read_bytes()))


@pytest.mark.slow
@pytest.mark.parametrize("cell", sorted(CELLS))
def test_a_dl19_tree_kick_print_binds_with_k2_s_certificate_and_a_derived_peak(cell):
    from dl18_b2 import B2_REFUSAL, relabelled
    from tree_route import verify
    leaf, q, cert = CELLS[cell]
    doc = _doc(cell)
    assert doc["full_board"]["certificate"] == cert and doc["full_board"]["qubit_label"]["theorem"] == "none (derived)"
    with pytest.raises(verify.Stop) as stop:                       # B2: DL19 prints the peak as certified
        verify.shave_tree_priced(doc, "full", leaf)
    assert B2_REFUSAL in str(stop.value.args[-1]) and "R:shave-tree-hybrid-kick" not in str(stop.value.args[-1])
    provider, rec = verify.shave_tree_priced(relabelled(doc), "full", leaf)
    p = rec["prices"]["1e-2"]
    assert (p["qubits"], p["qubitsStatus"], provider.ir_agreement["certificate"]) == (q, "derived", cert)
    # another kick certificate (the policy board's, or derived where K2 names one) is refused
    for other in (cert.replace("tree_", "").replace("_tree", ""), "Shor.AF.prod_approx"):
        bad = relabelled(doc)
        bad["full_board"]["certificate"] = other
        with pytest.raises(verify.Stop):
            verify.shave_tree_priced(bad, "full", leaf)


@pytest.mark.slow
def test_the_plain_tree_hybrid_is_unchanged_at_dl19():
    from tree_route import verify
    provider, rec = verify.shave_tree_priced(_doc("T-9"), "full", None)
    p = rec["prices"]["1e-2"]
    assert (p["qubits"], p["qubitsStatus"]) == (8495, "lean-certified")
    assert provider.ir_agreement["certificate"] == "Shor.IR.HRSHybrid.ShaveCert.afTreeHybrid_coherent_correct_printed"


def test_the_tree_kick_certificates_are_k2_s_and_cover_the_plain_core_only():
    from export_v2 import shave_ir as I
    assert I.TREE_KICK_CERTIFICATES == {
        ("scratch", "coherent"): "Shor.AF.j5_tree_coherent_kick",
        ("scratch", "semiclassical"): "Shor.AF.j5_tree_semiclassical_kick",
        ("hybrid", "coherent"): "Shor.AF.tree_hybrid_coherent_kick",
        ("hybrid", "semiclassical"): "Shor.AF.tree_hybrid_measured_kick"}
    assert all(name in I.KICK_STATEMENTS for name in I.TREE_KICK_CERTIFICATES.values())

"""#17h on the tree (lanes/D1tree/Tree17h.md, HKclean-backed, checked on wb-frozen-DL19, not yet promoted into a pin): the
tree hybrid in kick form with lane B's variants is correct by Shor.AF.tree_{cut,flag}_{measured,coherent}_kick. Subs stages
the names (`shave_ir.TREE_VARIANT_KICK_STAGED`) and takes one only once promoted (`TREE_VARIANT_KICK_PROMOTED`), for
exactly its configuration: the tree (never the policy board), its Step 3 / cuts variant, its readout, and cuts the
effective cut record (`cut_ledger.declaration`: declared and driver-merged cuts alike, DriverMerge.md), and only beside
the printed cut lowerer. The peak (Tree17hPeak.md) is separate: exact only on LeafForm, 4 <= W <= 64, the label naming it
at the priced Q."""
import pytest

#: the plain (unkicked) tree variant theorems a kick label names as theorem_plain, per (variant, readout): (name, Q)
PLAIN = {("flag", "coherent"): ("Shor.IR.HRSHybrid.ShaveCert.afTreeFlagHybrid_coherent_peak2048_printed", 8495),
         ("flag", "semiclassical"): ("Shor.IR.HRSHybrid.ShaveCert.afTreeFlagHybrid_measured_peak2048", 4399),
         ("cut", "coherent"): ("Shor.IR.HRSHybrid.ShaveCert.afTreeCutHybrid_coherent_peak2048_printed", 8495),
         ("cut", "semiclassical"): ("Shor.IR.HRSHybrid.ShaveCert.afTreeCutHybrid_measured_peak2048", 4399)}
POLICY_PLAIN = {("flag", "coherent"): ("Shor.IR.HRSHybrid.ShaveCert.afFlagHybrid_coherent_peak2048_printed", 8495),
                ("flag", "semiclassical"): ("Shor.IR.HRSHybrid.ShaveCert.afFlagHybrid_measured_peak2048", 4399),
                ("cut", "coherent"): ("Shor.IR.HRSHybrid.ShaveCert.afCutHybrid_coherent_peak2048_printed", 8495),
                ("cut", "semiclassical"): ("Shor.IR.HRSHybrid.ShaveCert.afCutHybrid_measured_peak2048", 4399)}
NAME = {("flag", "coherent"): "Shor.AF.tree_flag_coherent_kick", ("flag", "semiclassical"): "Shor.AF.tree_flag_measured_kick",
        ("cut", "coherent"): "Shor.AF.tree_cut_coherent_kick", ("cut", "semiclassical"): "Shor.AF.tree_cut_measured_kick"}


_LOW = {("cut", "semiclassical"): "Shor.IR.HRSHybrid.ShaveKick.afCutMeasuredHybridLK",
        ("cut", "coherent"): "Shor.IR.HRSHybrid.ShaveKick.afCutCoherentHybridLK",
        ("flag", "semiclassical"): "Shor.IR.HRSHybrid.ShaveKick.afFlagMeasuredHybridLK",     # lane K, G/FROM_K_17h.md
        ("flag", "coherent"): "Shor.IR.HRSHybrid.ShaveKick.afFlagCoherentHybridLK"}


def _check(I, variant, readout, certificate, *, tree=True, lowerer="auto"):
    lowerer = _LOW[(variant, readout)] if lowerer == "auto" else lowerer
    plain, q = (PLAIN if tree else POLICY_PLAIN)[(variant, readout)]
    label = {"theorem": I.LABEL_NONE, "theorem_plain": plain, "qubits": q,
             "qubits_status": "derived (not Lean-certified): the kick-form board's peak is stated, not proved"}
    return I.full_circuit_check(label, readout, "hybrid", q, certificate=certificate, tree=tree, variant=variant,
                                kick=True, kick_lowerer=lowerer)


def test_the_staged_names_are_the_handover_s_and_their_statements():
    from export_v2 import shave_ir as I
    assert I.TREE_VARIANT_KICK_STAGED == NAME
    assert all(n in I.KICK_STATEMENTS for n in NAME.values())
    assert I.TREE_VARIANT_KICK_PROMOTED is False                    # not in a pin yet


@pytest.mark.parametrize("variant", ["flag", "cut"])
@pytest.mark.parametrize("readout", ["coherent", "semiclassical"])
def test_until_promoted_a_tree_variant_kick_is_derived(variant, readout):
    from export_v2 import shave_ir as I
    assert _check(I, variant, readout, "derived") is None
    assert "certified by 'derived'" in _check(I, variant, readout, NAME[(variant, readout)])


@pytest.mark.parametrize("variant", ["flag", "cut"])
@pytest.mark.parametrize("readout", ["coherent", "semiclassical"])
def test_once_promoted_each_name_binds_its_own_configuration_only(variant, readout, monkeypatch):
    from export_v2 import shave_ir as I
    monkeypatch.setattr(I, "TREE_VARIANT_KICK_PROMOTED", True)
    assert _check(I, variant, readout, NAME[(variant, readout)]) is None
    # every other name (the other variant, the other readout) is refused
    for other in NAME.values():
        if other != NAME[(variant, readout)]:
            assert _check(I, variant, readout, other) is not None, other
    # the plain tree hybrid's kick theorem (K2) does not cover a variant
    plain_kick = I.TREE_KICK_CERTIFICATES[("hybrid", readout)]
    assert _check(I, variant, readout, plain_kick) is not None
    # an older print's derived is an under-claim
    assert _check(I, variant, readout, "derived") is None
    # the policy board: no final #17h theorem, the tree name is refused there
    assert _check(I, variant, readout, NAME[(variant, readout)], tree=False) is not None
    assert _check(I, variant, readout, "derived", tree=False) is None
    # the DL19 kick block's lowerer names the uncut run: the name is not bound without the printed cut lowerer
    assert _check(I, variant, readout, NAME[(variant, readout)], lowerer="Shor.IR.HRSHybrid.ShaveKick.afTreeMeasuredHybridK") \
        is not None
    assert _check(I, variant, readout, NAME[(variant, readout)], lowerer=None) is not None
    other = _LOW[(variant, "coherent" if readout == "semiclassical" else "semiclassical")]
    assert _check(I, variant, readout, NAME[(variant, readout)], lowerer=other) is not None
    # the other variant's constructor (a flag row printed with the cut lowerer, and back): refused
    swap = _LOW[("cut" if variant == "flag" else "flag", readout)]
    assert _check(I, variant, readout, NAME[(variant, readout)], lowerer=swap) is not None


def test_the_plain_tree_hybrid_kick_keeps_k2_s_name(monkeypatch):
    from export_v2 import shave_ir as I
    monkeypatch.setattr(I, "TREE_VARIANT_KICK_PROMOTED", True)
    label = {"theorem": I.LABEL_NONE, "theorem_plain": "Shor.IR.HRSHybrid.ShaveCert.afTreeHybrid_coherent_peak2048_printed",
             "qubits": 8495, "qubits_status": "derived (not Lean-certified)"}
    ok = dict(certificate="Shor.AF.tree_hybrid_coherent_kick", tree=True, variant="plain", kick=True)
    assert I.full_circuit_check(label, "coherent", "hybrid", 8495, **ok) is None
    assert I.full_circuit_check(label, "coherent", "hybrid", 8495,
                                **{**ok, "certificate": "Shor.AF.tree_flag_coherent_kick"}) is not None



@pytest.mark.parametrize("variant", ["flag", "cut"])
@pytest.mark.parametrize("readout", ["coherent", "semiclassical"])
def test_the_staged_peak_is_exact_on_its_coverage_only(variant, readout, monkeypatch):
    from export_v2 import shave_ir as I
    name = NAME[(variant, readout)] + "_peak"
    assert I.TREE_VARIANT_KICK_PEAK_STAGED[(variant, readout)] == name
    lab = {"theorem": name, "lean_qubits": 4492}
    ok = dict(leaf_only=True, W=49, lowerer=_LOW[(variant, readout)])
    assert I.tree_variant_kick_peak(variant, readout, lab, 4492, **ok) is None          # not promoted
    monkeypatch.setattr(I, "TREE_VARIANT_KICK_PROMOTED", True)
    assert I.tree_variant_kick_peak(variant, readout, lab, 4492, **ok) == name
    for bad in ({"leaf_only": False}, {"W": 3}, {"W": 65}, {"lowerer": None}):            # LeafForm, 4 <= W <= 64, lowerer
        assert I.tree_variant_kick_peak(variant, readout, lab, 4492, **{**ok, **bad}) is None, bad
    assert I.tree_variant_kick_peak(variant, readout, lab, 4493, **ok) is None             # the label at another Q
    assert I.tree_variant_kick_peak(variant, readout, {**lab, "theorem": I.LABEL_NONE}, 4492, **ok) is None
    assert I.tree_variant_kick_peak("plain", readout, lab, 4492, **ok) is None


def test_a_peak_named_label_is_refused_before_promotion_and_off_its_configuration(monkeypatch):
    from export_v2 import shave_ir as I
    lab = {"theorem": NAME[("flag", "semiclassical")] + "_peak", "lean_qubits": 4492, "qubits": 4492}
    kw = dict(certificate="derived", tree=True, variant="flag", kick=True, kick_lowerer=_LOW[("flag", "semiclassical")])
    assert I.full_circuit_check(lab, "semiclassical", "hybrid", 4492, **kw) is not None
    monkeypatch.setattr(I, "TREE_VARIANT_KICK_PROMOTED", True)
    assert I.full_circuit_check(lab, "semiclassical", "hybrid", 4492, **kw) is None
    for bad in ({"tree": False}, {"variant": "cut"}, {"kick": False}):
        assert I.full_circuit_check(lab, "semiclassical", "hybrid", 4492, **{**kw, **bad}) is not None, bad
    assert I.full_circuit_check(lab, "coherent", "hybrid", 4492, **kw) is not None

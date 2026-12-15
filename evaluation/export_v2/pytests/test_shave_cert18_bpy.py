"""CERT18 (af/build18 `322dd1e21`, `build18/CERT_COVERAGE.md`) on DL18's own printed full documents (lane Bpy's review of
the reader, `test_shave_cert18` beside it holds the printed fields).

The fixtures `data/shave/dl18/bpy/*.json.gz` are DL18's prints (`wb-frozen-DL18` `8af0e74e6`, lane Bpy
`print18/PrintDL18_certdocs.lean`, the executables' path: `policyMainFull` / `treePolicyMainFull`). Every document binds and
prices, and the ranked view carries the document's own certificate: K5's theorem on J5 and the plain hybrid in kick form,
`derived` on the flag-carry hybrid, the tree's J5 in kick form and the banded run, P-Q4's on the quotient board. It never
carries the unkicked circuit's theorem or certificate; a kick-form or banded Q is derived, and no proof record labels it."""
import gzip
import json
from pathlib import Path

import pytest

import sys as _sys
_sys.path.insert(0, str(Path(__file__).resolve().parent))      # `dl18_b2`

DATA = Path(__file__).resolve().parent / "data" / "shave" / "dl18" / "bpy"
BAND = {"data": {"backend": "ross_selinger", "target": "approximate", "max_error": "25e-5"}}


def _doc(name):
    # PREAUDIT B2: a DL18 kick-form / banded print is refused as printed (`test_dl18_s_kick_and_banded_labels_are_refused_
    # as_printed`); bound here as the fixed printer labels it (`dl18_b2.relabelled`)
    from dl18_b2 import relabelled
    return relabelled(json.loads(gzip.decompress((DATA / f"{name}.json.gz").read_bytes())))


def _uniform():
    from export_v2 import phase_leaf
    return phase_leaf.Leaf("uniform")


#: (document, price_views options, ranked Q, certificate, qubitsStatus)
POLICY = [
    ("j5-uniform-coh", lambda: dict(leaf=_uniform()), 12980, "Shor.AF.j5_coherent_kick", "derived"),
    ("j5-uniform-semi", lambda: dict(leaf=_uniform(), measured=True), 8888, "Shor.AF.j5_semiclassical_kick", "derived"),
    ("hyb-uniform-semi", lambda: dict(leaf=_uniform(), measured=True, hybrid=True), 4492, "Shor.AF.hybrid_measured_kick", "derived"),
    ("hyb-uniform-coh", lambda: dict(leaf=_uniform(), hybrid=True), 8587, "Shor.AF.hybrid_coherent_kick", "derived"),
    ("flag-uniform-semi", lambda: dict(leaf=_uniform(), measured=True, hybrid=True), 4492, "derived", "derived"),
    ("hyb-plain-semi", lambda: dict(measured=True, hybrid=True), 4399, "Shor.IR.HRSHybrid.ShaveCert.afHybrid_measured_correct",
     "lean-certified"),
    ("j5-plain-semi", lambda: dict(measured=True), 8799, "Shor.PhaseProductLowerer.ReferenceAF.j5_semiclassical_correct",
     "lean-certified"),
    ("q-exact", lambda: dict(measured=True, design={"quotient": "quotient-exact"}), 4412,
     "Shor.AF.Quotient.quotientSemiclassicalCorrect", "lean-certified"),
    ("q-catalytic", lambda: dict(measured=True, design={"quotient": "quotient-catalytic"}), 4490, "derived", "lean-certified"),
    ("band-data-semi", lambda: dict(measured=True, design=BAND), 8799, "derived", "derived"),
]
PLAIN_CERTS = ("Shor.PhaseProductLowerer.ReferenceAF.j5_coherent_correct",
               "Shor.PhaseProductLowerer.ReferenceAF.j5_semiclassical_correct",
               "Shor.IR.HRSHybrid.ShaveCert.afHybrid_measured_correct", "Shor.IR.HRSHybrid.ShaveCert.afHybrid_coherent_correct",
               "Shor.IR.HRSHybrid.ShaveCert.afFlagHybrid_measured_correct")


@pytest.fixture(scope="module")
def eng():
    from export_v2 import engine
    return engine.load()


@pytest.mark.parametrize("name,kw,Q,cert,status", POLICY, ids=[c[0] for c in POLICY])
def test_each_dl18_document_binds_and_prices_with_its_own_certificate(eng, name, kw, Q, cert, status):
    import intake_v2
    from export_v2 import mapping, pricing
    d = _doc(name)
    assert d["certificate"] == cert                                   # the print itself (CERT_COVERAGE)
    pp = intake_v2.shave_document(eng, d, "pp")
    view = pricing.price_views(pp, "x", "1e-2", ["full"], **kw())["full"]
    panel = pp.panel(view, board="full", epoch="e", row_id="r" * 40, delta="1e-2", verification={})
    assert mapping.ranked_price_of(panel["fullRun"])["qubits"] == Q
    sh = view["shave"]
    assert sh["certificate"] == cert and sh["qubitsStatus"] == status
    if status == "derived":
        assert all(rec.get("label") is None for rec in sh["proofs"].values())     # no proof record labels a derived Q
    if "afKick" in view["full"]:
        assert sh["certificate"] not in PLAIN_CERTS


def test_the_tree_j5_in_kick_form_is_derived_on_the_tree_route():
    from tree_route import verify
    provider, rec = verify.shave_tree_priced(_doc("tree-j5-uniform-semi"), "full", {"form": "uniform"})
    p = rec["prices"]["1e-2"]
    assert (p["qubits"], p["qubitsStatus"], provider.ir_agreement["certificate"]) == (8888, "derived", "derived")
    assert p["proofs"]["full"]["label"] is None
    provider, rec = verify.shave_tree_priced(_doc("tree-j5-plain-semi"), "full", None)
    assert provider.ir_agreement["certificate"] == "Shor.PhaseProductLowerer.ReferenceAF.j5Tree_semiclassical_correct"
    assert rec["prices"]["1e-2"]["qubits"] == 8799


@pytest.mark.parametrize("name, q, status, cert, T", [
    ("tree-q-exact", 4412, "lean-certified", "Shor.AF.Quotient.quotientTreeSemiclassicalCorrect", 4.0426e13),
    ("tree-q-catalytic", 4490, "derived", "derived", 3.4084e13)])
def test_a_tree_s_quotient_board_binds_on_the_tree_route(name, q, status, cert, T):
    # subs item 1 (M6w): the tree's quotient full board is read (entry shave_quotient_readout_round: semiclassical), its kick
    # form's lowerer `quotientTreeSemiclassicalK` admitted, its W1 templates instantiated against the census, and priced:
    # quotient-exact Lean-certified (quotientTreePeak2048, P-Q4); the tree's kick label derived (P-Q5's tree twin is open)
    import math
    from tree_route import verify
    provider, rec = verify.shave_tree_priced(_doc(name), "full", None)
    p = rec["prices"]["1e-2"]
    fb = provider.ir_agreement["fullBoard"]
    assert (p["qubits"], p["qubitsStatus"], provider.ir_agreement["certificate"]) == (q, status, cert)
    assert math.isclose(p["T"], T, rel_tol=1e-4)
    assert (fb["comparator"], fb["readout"], fb["quotientW1"]["agrees"]) == ("quotient", "semiclassical", True)
    assert verify.shave_tree_priced(_doc(name), "pp", None)[1]["prices"]["1e-2"]["qubits"] == 4096


def test_the_cut_hybrid_in_kick_form_keeps_the_b2_gate(eng):
    from dl18_b2 import B2_REFUSAL
    import intake_v2
    from export_v2 import pricing
    raw = json.loads(gzip.decompress((DATA / "cut-uniform-semi.json.gz").read_bytes()))
    with pytest.raises(ValueError, match=B2_REFUSAL):
        pricing.price_views(intake_v2.shave_document(eng, raw, "pp"), "x", "1e-2", ["full"],
                            leaf=_uniform(), measured=True, hybrid=True)
    pp = intake_v2.shave_document(eng, _doc("cut-uniform-semi"), "pp")
    view = pricing.price_views(pp, "x", "1e-2", ["full"], leaf=_uniform(), measured=True, hybrid=True)["full"]
    assert view["full"]["afKick"]["cutLedger"] == view["full"]["hybrid"]["cutLedger"]
    assert view["shave"]["certificate"] == "derived"


# ---------------------------------------------------------------------------------------------- the rule itself

def _label(theorem, **kw):
    return {"theorem": theorem, "qubits": 8799, "exponent": {"exponent_bits": 4095, "register_width": 1}, **kw}


def test_a_kick_form_or_banded_label_must_be_cert18_s():
    from export_v2 import shave_ir as I
    plain = "Shor.PhaseProductLowerer.ReferenceAF.j5Semiclassical_peak2048"
    derived = _label(I.LABEL_NONE, theorem_plain=plain)
    ok = dict(readout="semiclassical", comparator="scratch", priced=8799)
    # the pre-build-18 kick document (the plain theorem and certificate under a kick form): refused
    assert "a plain circuit's theorem" in I.full_circuit_check(_label(plain), **ok, kick=True,
                                                    certificate="Shor.PhaseProductLowerer.ReferenceAF.j5_semiclassical_correct")
    # CERT18's label with the plain certificate: refused; with K5's: admitted
    assert "certified by 'Shor.AF.j5_semiclassical_kick'" in I.full_circuit_check(
        derived, **ok, kick=True, certificate="Shor.PhaseProductLowerer.ReferenceAF.j5_semiclassical_correct")
    assert I.full_circuit_check(derived, **ok, kick=True, certificate="Shor.AF.j5_semiclassical_kick") is None
    # a kick-form label without a certificate: refused (nothing says what covers the circuit)
    assert "names no certificate" in I.full_circuit_check(derived, **ok, kick=True, certificate=None)
    # banded: derived only
    assert I.full_circuit_check(derived, **ok, band=True, certificate="derived") is None
    assert I.full_circuit_check(derived, **ok, band=True, certificate="Shor.AF.j5_semiclassical_kick") is not None
    # a `none (derived)` label on a row that prices neither: refused
    assert "prices the plain circuit" in I.full_circuit_check(derived, **ok, certificate="derived")
    # the tree's J5 in kick form is derived (no statement)
    assert I.full_circuit_check(derived, **ok, kick=True, tree=True, certificate="Shor.AF.j5_semiclassical_kick") is not None



# ---------------------------------------------------------------------------------------------- #27k, staged

def test_the_tree_hybrid_kick_switch_lifts_the_refusal_but_never_the_certificate_rule(eng, monkeypatch):
    """`TREE_HYBRID_KICK_OPEN` (and the gate's twin) lifts #27k's refusal once ForShor prints the tree hybrid's kick form. Even
    then a document that names the plain tree hybrid's label and certificate (DL11's) is refused: the price carries only the
    certificate that covers the kick-form circuit (derived, or `TREE_KICK_CERTIFICATES`)."""
    import intake_v2
    from export_v2 import pricing, shave_kick_scoped as S
    d = json.loads((DATA.parent.parent / "dl11_sample_tree_hybrid_measured.json").read_text())
    sel = {"schema": "forshor.primitive-selection/v1", "scope": "pp", "backend": "catalytic-b2"}
    tp = intake_v2.shave_tree_document(d, d["raw"])
    monkeypatch.setattr(S, "TREE_HYBRID_KICK_OPEN", False)
    with pytest.raises(ValueError, match="R:shave-tree-hybrid-kick"):
        pricing.price_views(tp, "t", "1e-2", ["full"], measured=True, hybrid=True, full_primitive=sel)
    monkeypatch.setattr(S, "TREE_HYBRID_KICK_OPEN", True)             # DL19: lifted
    with pytest.raises(ValueError, match="plain circuit's theorem"):
        pricing.price_views(tp, "t", "1e-2", ["full"], measured=True, hybrid=True, full_primitive=sel)


def S_open():
    from export_v2 import shave_kick_scoped as S
    return S.TREE_HYBRID_KICK_OPEN is True


def test_the_gate_s_tree_hybrid_kick_switch(monkeypatch):
    import sys
    sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
    from scripts.ci import policy_source as ps
    assert ps.SHAVE_TREE_HYBRID_KICK_OPEN is True and S_open()            # #27k lifted at DL19 (7b07dd5fb)
